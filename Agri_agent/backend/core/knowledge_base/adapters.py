"""Adapters for loading agriculture knowledge from multiple source families.

These adapters normalize local export files into a common record shape so the
rest of the indexing pipeline can remain stable while the project evolves from
demo data toward real agricultural knowledge sources.
"""

from __future__ import annotations

import csv
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


FIELD_ALIASES = {
    "title": ("title", "name", "article_title", "entry_title"),
    "crop": ("crop", "crop_name", "host", "host_crop", "plant", "plant_name"),
    "disease": ("disease", "disease_name", "problem", "pest", "pest_name"),
    "symptoms": ("symptoms", "symptom", "symptom_keywords", "key_symptoms", "signs"),
    "causes_pathogen": (
        "causes_pathogen",
        "causes_or_pathogen",
        "cause",
        "causes",
        "pathogen",
        "causal_agent",
        "pathogen_type",
    ),
    "favorable_conditions": (
        "favorable_conditions",
        "favourable_conditions",
        "conditions",
        "climate_tags",
        "risk_conditions",
        "environment",
        "favorable_environment",
    ),
    "management": (
        "management",
        "control",
        "controls",
        "treatment",
        "treatments",
        "recommendations",
        "advice",
        "management_summary",
    ),
    "source_name": ("source_name", "source", "publisher", "organization"),
    "source_url": ("source_url", "url", "link", "source_link"),
    "language": ("language", "lang"),
    "license_info": ("license_info", "license"),
    "raw_text": (
        "raw_text",
        "body_text",
        "content",
        "body",
        "text",
        "description",
        "summary",
    ),
}

SECTION_ALIASES = {
    "symptoms": {
        "symptoms",
        "symptom",
        "signs",
        "sign and symptoms",
        "signs and symptoms",
        "key symptoms",
    },
    "causes_pathogen": {
        "cause",
        "causes",
        "pathogen",
        "causal agent",
        "what causes it",
    },
    "favorable_conditions": {
        "favorable conditions",
        "favourable conditions",
        "conditions",
        "risk conditions",
        "favorable environment",
        "environment",
        "high risk conditions",
    },
    "management": {
        "management",
        "control",
        "controls",
        "management and control",
        "treatment",
        "recommendations",
        "advice",
        "what to do",
    },
}

CROP_ALIASES = {
    "grape": "grape",
    "grapes": "grape",
    "vine": "grape",
    "tomato": "tomato",
    "tomatoes": "tomato",
    "rice": "rice",
    "paddy": "rice",
    "cucumber": "cucumber",
    "cucumbers": "cucumber",
}


@dataclass(slots=True)
class AdapterContext:
    path: Path
    source_family: str
    input_format: str


@dataclass(slots=True)
class StructuredKnowledgeRecord:
    source_family: str
    record_format: str
    title: str
    crop: str
    disease: str
    symptoms: list[str]
    causes_pathogen: str
    favorable_conditions: list[str]
    management: list[str]
    source_name: str
    source_url: str
    language: str
    license_info: str
    raw_text: str
    metadata: dict[str, Any]

    def to_payload(self) -> dict[str, Any]:
        return {
            "source_family": self.source_family,
            "record_format": self.record_format,
            "title": self.title,
            "crop": self.crop,
            "disease": self.disease,
            "symptoms": list(self.symptoms),
            "causes_pathogen": self.causes_pathogen,
            "favorable_conditions": list(self.favorable_conditions),
            "management": list(self.management),
            "source_name": self.source_name,
            "source_url": self.source_url,
            "language": self.language,
            "license_info": self.license_info,
            "raw_text": self.raw_text,
            "metadata": dict(self.metadata),
        }


class BaseKnowledgeAdapter(ABC):
    """Base adapter for local knowledge exports."""

    source_family = "generic"

    def __init__(self, context: AdapterContext) -> None:
        self.context = context

    @abstractmethod
    def parse(self) -> list[dict[str, Any]]:
        """Parse the adapter input file into normalized record payloads."""


class SampleJsonAdapter(BaseKnowledgeAdapter):
    source_family = "sample_demo"

    def parse(self) -> list[dict[str, Any]]:
        payload = json.loads(self.context.path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError("Sample knowledge data must be a JSON list of records.")
        return [self._normalize_sample_record(item) for item in payload if isinstance(item, dict)]

    def _normalize_sample_record(self, record: dict[str, Any]) -> dict[str, Any]:
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        raw_text = str(record.get("content") or "").strip()
        management = _extract_management_items(
            record.get("management") or metadata.get("management") or raw_text
        )
        return StructuredKnowledgeRecord(
            source_family=self.source_family,
            record_format="json",
            title=str(record.get("title") or "Untitled Agriculture Record").strip(),
            crop=_normalize_crop(record.get("crop")),
            disease=_normalize_text(record.get("disease")).lower(),
            symptoms=_clean_list(record.get("symptoms") or metadata.get("symptom_keywords")),
            causes_pathogen=_normalize_text(
                record.get("causes_pathogen") or metadata.get("pathogen_type")
            ),
            favorable_conditions=_clean_list(
                record.get("favorable_conditions") or metadata.get("climate_tags")
            ),
            management=management,
            source_name=str(record.get("source_name") or "Open Agriculture Sample Dataset").strip(),
            source_url=str(record.get("source_url") or "").strip(),
            language=str(record.get("language") or "en").strip(),
            license_info=str(record.get("license_info") or "").strip(),
            raw_text=raw_text,
            metadata=metadata,
        ).to_payload()


class PlantwisePlusAdapter(BaseKnowledgeAdapter):
    source_family = "plantwiseplus"

    def parse(self) -> list[dict[str, Any]]:
        if self.context.input_format == "json":
            return self._parse_json()
        if self.context.input_format == "csv":
            return self._parse_csv()
        if self.context.input_format in {"html", "htm"}:
            return [self._parse_sectioned_document(_html_to_text(self.context.path.read_text(encoding="utf-8")))]
        if self.context.input_format in {"txt", "text", "md"}:
            return [self._parse_sectioned_document(self.context.path.read_text(encoding="utf-8"))]
        raise ValueError(
            f"Unsupported PlantwisePlus input format: {self.context.input_format}"
        )

    def _parse_json(self) -> list[dict[str, Any]]:
        payload = json.loads(self.context.path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            candidate_lists = [
                payload.get("records"),
                payload.get("items"),
                payload.get("data"),
            ]
            for candidate in candidate_lists:
                if isinstance(candidate, list):
                    payload = candidate
                    break
            else:
                payload = [payload]
        if not isinstance(payload, list):
            raise ValueError("PlantwisePlus JSON payload must be a list or object.")
        return [self._normalize_mapping_record(item) for item in payload if isinstance(item, dict)]

    def _parse_csv(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        with self.context.path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                rows.append(self._normalize_mapping_record(dict(row)))
        return rows

    def _parse_sectioned_document(self, text: str) -> dict[str, Any]:
        sections = _extract_sections(text)
        title = _first_nonempty_line(text) or self.context.path.stem.replace("_", " ").title()
        crop = _normalize_crop(
            _pick_section_value(text, sections, "crop") or _infer_crop_from_text(title)
        )
        disease = _normalize_text(
            _pick_section_value(text, sections, "disease") or _infer_disease_from_title(title, crop)
        ).lower()
        symptoms = _clean_list(sections.get("symptoms")) or _extract_bullets_from_text(
            sections.get("symptoms", "")
        )
        favorable_conditions = _clean_list(sections.get("favorable_conditions"))
        management = _clean_list(sections.get("management")) or _extract_management_items(text)
        causes_pathogen = _normalize_text(sections.get("causes_pathogen"))

        return StructuredKnowledgeRecord(
            source_family=self.source_family,
            record_format=self.context.input_format,
            title=title,
            crop=crop,
            disease=disease,
            symptoms=symptoms,
            causes_pathogen=causes_pathogen,
            favorable_conditions=favorable_conditions,
            management=management,
            source_name="PlantwisePlus Knowledge Bank",
            source_url="",
            language="en",
            license_info="",
            raw_text=_normalize_text(text),
            metadata={"section_map": sections},
        ).to_payload()

    def _normalize_mapping_record(self, record: dict[str, Any]) -> dict[str, Any]:
        title = _pick_alias(record, "title") or "PlantwisePlus Record"
        crop = _normalize_crop(_pick_alias(record, "crop") or _infer_crop_from_text(title))
        disease = _normalize_text(
            _pick_alias(record, "disease") or _infer_disease_from_title(title, crop)
        ).lower()
        raw_text = _normalize_text(_pick_alias(record, "raw_text"))
        symptoms = _clean_list(_pick_alias(record, "symptoms"))
        favorable_conditions = _clean_list(_pick_alias(record, "favorable_conditions"))
        management = _clean_list(_pick_alias(record, "management")) or _extract_management_items(raw_text)
        causes_pathogen = _normalize_text(_pick_alias(record, "causes_pathogen"))
        metadata = {
            key: value
            for key, value in record.items()
            if key not in _all_alias_names()
        }
        return StructuredKnowledgeRecord(
            source_family=self.source_family,
            record_format=self.context.input_format,
            title=title,
            crop=crop,
            disease=disease,
            symptoms=symptoms,
            causes_pathogen=causes_pathogen,
            favorable_conditions=favorable_conditions,
            management=management,
            source_name=_normalize_text(_pick_alias(record, "source_name")) or "PlantwisePlus Knowledge Bank",
            source_url=_normalize_text(_pick_alias(record, "source_url")),
            language=_normalize_text(_pick_alias(record, "language")) or "en",
            license_info=_normalize_text(_pick_alias(record, "license_info")),
            raw_text=raw_text or _compose_raw_text(title, symptoms, causes_pathogen, favorable_conditions, management),
            metadata=metadata,
        ).to_payload()


class EPPOMappingAdapter(PlantwisePlusAdapter):
    source_family = "eppo"

    def _normalize_mapping_record(self, record: dict[str, Any]) -> dict[str, Any]:
        payload = super()._normalize_mapping_record(record)
        payload["source_family"] = self.source_family
        payload["source_name"] = payload.get("source_name") or "EPPO Mapping"
        return payload


def parse_knowledge_records(
    path: str | Path,
    *,
    source_family: str | None = None,
    input_format: str | None = None,
) -> list[dict[str, Any]]:
    """Parse a local knowledge source export into normalized record payloads."""

    resolved_path = Path(path).resolve()
    resolved_format = _detect_input_format(resolved_path, explicit=input_format)
    resolved_source_family = _resolve_source_family(
        source_family=source_family,
        path=resolved_path,
    )
    context = AdapterContext(
        path=resolved_path,
        source_family=resolved_source_family,
        input_format=resolved_format,
    )
    adapter_cls = _adapter_registry().get(resolved_source_family, PlantwisePlusAdapter)
    adapter = adapter_cls(context)
    return adapter.parse()


def _adapter_registry() -> dict[str, type[BaseKnowledgeAdapter]]:
    return {
        "sample_demo": SampleJsonAdapter,
        "plantwiseplus": PlantwisePlusAdapter,
        "eppo": EPPOMappingAdapter,
        "eppo_mapping": EPPOMappingAdapter,
    }


def _resolve_source_family(*, source_family: str | None, path: Path) -> str:
    normalized = _normalize_text(source_family).lower()
    if normalized:
        return normalized

    path_hint = path.as_posix().lower()
    if "plantwise" in path_hint:
        return "plantwiseplus"
    if "eppo" in path_hint:
        return "eppo"
    if "sample_open_agri_data" in path_hint:
        return "sample_demo"
    if path.suffix.lower() == ".json":
        return "sample_demo"
    return "plantwiseplus"


def _detect_input_format(path: Path, *, explicit: str | None) -> str:
    normalized = _normalize_text(explicit).lower().lstrip(".")
    if normalized:
        return normalized
    suffix = path.suffix.lower().lstrip(".")
    return suffix or "text"


def _extract_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current_key = "raw_text"
    sections[current_key] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        section_key = _match_section_heading(line)
        if section_key:
            current_key = section_key
            sections.setdefault(current_key, [])
            continue
        sections.setdefault(current_key, []).append(line)
    return {
        key: "\n".join(values).strip()
        for key, values in sections.items()
        if any(value.strip() for value in values)
    }


def _match_section_heading(line: str) -> str | None:
    heading = re.sub(r"[:：\-\s]+$", "", line).strip().lower()
    for canonical, aliases in SECTION_ALIASES.items():
        if heading in aliases:
            return canonical
    return None


def _pick_section_value(text: str, sections: dict[str, str], key: str) -> str:
    direct = sections.get(key)
    if direct:
        return direct
    match = re.search(rf"{re.escape(key.replace('_', ' '))}\s*[:：]\s*(.+)", text, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def _pick_alias(record: dict[str, Any], canonical_name: str) -> Any:
    for alias in FIELD_ALIASES.get(canonical_name, ()):
        if alias in record and record[alias] not in (None, ""):
            return record[alias]
    return None


def _all_alias_names() -> set[str]:
    return {alias for aliases in FIELD_ALIASES.values() for alias in aliases}


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.strip().split())
    if isinstance(value, (list, tuple, set)):
        return "; ".join(_normalize_text(item) for item in value if _normalize_text(item))
    if isinstance(value, dict):
        return "; ".join(
            f"{_normalize_text(key)}: {_normalize_text(item)}"
            for key, item in value.items()
            if _normalize_text(item)
        )
    return str(value).strip()


def _clean_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        candidates = re.split(r"(?:\n+|;|,|\u2022)", value)
    elif isinstance(value, dict):
        candidates = [
            _normalize_text(item)
            for item in value.values()
        ]
    else:
        candidates = []
        for item in value if isinstance(value, (list, tuple, set)) else [value]:
            if isinstance(item, str):
                candidates.extend(re.split(r"(?:\n+|;|,|\u2022)", item))
            else:
                candidates.append(_normalize_text(item))
    cleaned: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = " ".join((candidate or "").strip().split())
        if not normalized:
            continue
        lowered = normalized.lower()
        if lowered not in seen:
            cleaned.append(normalized)
            seen.add(lowered)
    return cleaned


def _extract_bullets_from_text(text: str) -> list[str]:
    bullets = re.findall(r"(?:^|\n)\s*(?:[-*•]|\d+\.)\s+(.+)", text or "")
    return _clean_list(bullets)


def _extract_management_items(text: Any) -> list[str]:
    content = _normalize_text(text)
    if not content:
        return []
    sentences = re.split(r"(?<=[.!?])\s+", content)
    keywords = {
        "remove",
        "apply",
        "avoid",
        "improve",
        "monitor",
        "prune",
        "sanitize",
        "destroy",
        "spray",
        "fungicide",
        "bactericide",
        "drainage",
        "airflow",
        "rotation",
    }
    items = []
    for sentence in sentences:
        normalized = " ".join(sentence.strip().split())
        if not normalized:
            continue
        lowered = normalized.lower()
        if any(keyword in lowered for keyword in keywords):
            items.append(normalized.rstrip("."))
    return _clean_list(items[:6])


def _first_nonempty_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def _normalize_crop(value: Any) -> str:
    normalized = _normalize_text(value).lower()
    if not normalized:
        return ""
    for alias, canonical in CROP_ALIASES.items():
        if alias in normalized:
            return canonical
    return normalized


def _infer_crop_from_text(text: str) -> str:
    lowered = _normalize_text(text).lower()
    for alias, canonical in CROP_ALIASES.items():
        if alias in lowered:
            return canonical
    return ""


def _infer_disease_from_title(title: str, crop: str) -> str:
    lowered = _normalize_text(title).lower()
    if crop and lowered.startswith(crop):
        lowered = lowered[len(crop) :].strip(" -:;,")
    return lowered


def _compose_raw_text(
    title: str,
    symptoms: list[str],
    causes_pathogen: str,
    favorable_conditions: list[str],
    management: list[str],
) -> str:
    parts = [title]
    if symptoms:
        parts.append("Symptoms: " + "; ".join(symptoms))
    if causes_pathogen:
        parts.append("Cause or pathogen: " + causes_pathogen)
    if favorable_conditions:
        parts.append("Favorable conditions: " + "; ".join(favorable_conditions))
    if management:
        parts.append("Management: " + "; ".join(management))
    return "\n".join(part for part in parts if part)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"p", "div", "section", "article", "li", "br", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if data and data.strip():
            self.parts.append(data.strip())


def _html_to_text(html_text: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(html_text)
    text = unescape(" ".join(parser.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())
