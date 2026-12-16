"""Normalization and indexing helpers for structured agriculture knowledge."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from core.embeddings.base import EmbeddingClient
from core.knowledge_base.adapters import parse_knowledge_records
from database.models import KnowledgeBaseChunk, KnowledgeSource

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
DEFAULT_OPEN_AGRI_DATA_PATH = PROJECT_ROOT / "backend" / "data" / "sample_open_agri_data.json"
DEFAULT_CHUNK_SIZE = int(os.getenv("KB_CHUNK_SIZE", "700"))
DEFAULT_CHUNK_OVERLAP = int(os.getenv("KB_CHUNK_OVERLAP", "120"))


@dataclass(slots=True)
class NormalizedKnowledgeRecord:
    source_family: str
    record_format: str
    source_name: str
    source_type: str
    source_url: str
    language: str
    license_info: str
    crop: str
    disease: str
    title: str
    raw_text: str
    symptoms: list[str]
    causes_pathogen: str
    favorable_conditions: list[str]
    management: list[str]
    metadata: dict[str, Any]

    @property
    def content(self) -> str:
        return self.raw_text


@dataclass(slots=True)
class KnowledgeChunkPayload:
    crop: str
    disease: str
    title: str
    chunk_text: str
    chunk_index: int
    language: str
    metadata_json: dict[str, Any]
    embedding: list[float] | None = None


def resolve_project_path(path_value: str | Path | None) -> Path:
    configured_default = os.getenv("OPEN_AGRI_DATA_PATH")
    candidate = Path(path_value or configured_default or DEFAULT_OPEN_AGRI_DATA_PATH)
    possible_paths = [
        candidate,
        BACKEND_ROOT / candidate,
        PROJECT_ROOT / candidate,
        DEFAULT_OPEN_AGRI_DATA_PATH,
    ]
    for path in possible_paths:
        if path.exists():
            return path.resolve()
    return possible_paths[0].resolve()


def load_open_agri_records(
    path: str | Path | None = None,
    *,
    source_family: str | None = None,
    input_format: str | None = None,
) -> list[dict[str, Any]]:
    resolved_path = resolve_project_path(path)
    return parse_knowledge_records(
        resolved_path,
        source_family=source_family,
        input_format=input_format,
    )


def normalize_open_agri_record(record: dict[str, Any]) -> NormalizedKnowledgeRecord:
    metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    source_family = _normalize_text(record.get("source_family") or metadata.get("source_family") or "sample_demo").lower()
    record_format = _normalize_text(record.get("record_format") or record.get("source_type") or "json").lower()
    raw_text = _normalize_text(
        record.get("raw_text")
        or record.get("body_text")
        or record.get("content")
        or metadata.get("body_text")
        or metadata.get("raw_text")
        or ""
    )
    title = _normalize_text(record.get("title") or metadata.get("title") or "Untitled Agriculture Record")
    crop = _normalize_text(record.get("crop") or metadata.get("crop")).lower()
    disease = _normalize_text(record.get("disease") or metadata.get("disease")).lower()
    symptoms = _clean_list(record.get("symptoms") or metadata.get("symptoms") or metadata.get("symptom_keywords"))
    causes_pathogen = _normalize_text(
        record.get("causes_pathogen")
        or record.get("causes_or_pathogen")
        or metadata.get("causes_pathogen")
        or metadata.get("causes_or_pathogen")
        or metadata.get("pathogen_type")
    )
    favorable_conditions = _clean_list(
        record.get("favorable_conditions")
        or metadata.get("favorable_conditions")
        or metadata.get("climate_tags")
    )
    management = _clean_list(
        record.get("management")
        or record.get("management_summary")
        or metadata.get("management")
        or metadata.get("management_summary")
    )
    if not management and raw_text:
        management = _extract_management_items(raw_text)

    return NormalizedKnowledgeRecord(
        source_family=source_family,
        record_format=record_format,
        source_name=_normalize_text(record.get("source_name") or "Open Agriculture Source"),
        source_type=record_format,
        source_url=_normalize_text(record.get("source_url")),
        language=_normalize_text(record.get("language") or os.getenv("KB_DEFAULT_LANGUAGE", "en")),
        license_info=_normalize_text(record.get("license_info")),
        crop=crop,
        disease=disease,
        title=title,
        raw_text=raw_text or _compose_supporting_text(title, symptoms, causes_pathogen, favorable_conditions, management),
        symptoms=symptoms,
        causes_pathogen=causes_pathogen,
        favorable_conditions=favorable_conditions,
        management=management,
        metadata=metadata,
    )


def build_chunk_text(record: NormalizedKnowledgeRecord, chunk_index: int, section_text: str) -> str:
    evidence_summary = _build_evidence_summary(
        disease=record.disease,
        symptoms=record.symptoms,
        causes_pathogen=record.causes_pathogen,
        favorable_conditions=record.favorable_conditions,
    )
    management_summary = _build_management_summary(record.management, record.raw_text)
    parts = [
        f"Title: {record.title}",
        f"Crop: {record.crop or 'unknown'}",
        f"Disease: {record.disease or 'unknown'}",
    ]
    if evidence_summary:
        parts.append("Evidence summary: " + evidence_summary)
    if record.symptoms:
        parts.append("Symptoms: " + "; ".join(record.symptoms))
    if record.causes_pathogen:
        parts.append("Causes or pathogen: " + record.causes_pathogen)
    if record.favorable_conditions:
        parts.append("Favorable conditions: " + "; ".join(record.favorable_conditions))
    if management_summary:
        parts.append("Management summary: " + management_summary)
    if record.management:
        parts.append("Management details: " + "; ".join(record.management[:6]))
    if record.source_name:
        parts.append(f"Source name: {record.source_name}")
    if record.source_url:
        parts.append(f"Source URL: {record.source_url}")
    parts.append(f"Chunk index: {chunk_index}")
    if section_text.strip():
        parts.append("Supporting passage: " + section_text.strip())
    return "\n".join(part for part in parts if part)


def chunk_record(
    record: NormalizedKnowledgeRecord,
    *,
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[KnowledgeChunkPayload]:
    max_chars = max(220, int(chunk_size or DEFAULT_CHUNK_SIZE))
    overlap_chars = max(0, min(int(overlap or DEFAULT_CHUNK_OVERLAP), max_chars // 2))
    content = record.raw_text or _compose_supporting_text(
        record.title,
        record.symptoms,
        record.causes_pathogen,
        record.favorable_conditions,
        record.management,
    )

    sections = [section.strip() for section in re.split(r"\n\s*\n", content) if section.strip()]
    if not sections and content:
        sections = [content.strip()]

    raw_chunks: list[str] = []
    for section in sections:
        if len(section) <= max_chars:
            raw_chunks.append(section)
            continue
        step = max(1, max_chars - overlap_chars)
        for start in range(0, len(section), step):
            window = section[start : start + max_chars].strip()
            if window:
                raw_chunks.append(window)
            if start + max_chars >= len(section):
                break

    if not raw_chunks:
        raw_chunks = [record.title]

    chunk_payloads: list[KnowledgeChunkPayload] = []
    for chunk_index, chunk_text in enumerate(raw_chunks):
        section_text = chunk_text.strip()
        evidence_summary = _build_evidence_summary(
            disease=record.disease,
            symptoms=record.symptoms,
            causes_pathogen=record.causes_pathogen,
            favorable_conditions=record.favorable_conditions,
        )
        management_summary = _build_management_summary(record.management, record.raw_text)
        metadata_json = {
            "source_name": record.source_name,
            "source_type": record.source_type,
            "source_url": record.source_url,
            "license_info": record.license_info,
            "source_family": record.source_family,
            "record_format": record.record_format,
            "symptoms": list(record.symptoms),
            "causes_pathogen": record.causes_pathogen,
            "favorable_conditions": list(record.favorable_conditions),
            "management": list(record.management),
            "management_summary": management_summary,
            "evidence_summary": evidence_summary,
            "supporting_passage": section_text,
            **record.metadata,
        }
        chunk_payloads.append(
            KnowledgeChunkPayload(
                crop=record.crop,
                disease=record.disease,
                title=record.title,
                chunk_text=build_chunk_text(record, chunk_index, section_text),
                chunk_index=chunk_index,
                language=record.language,
                metadata_json=metadata_json,
            )
        )
    return chunk_payloads


def upsert_knowledge_source(
    session: Session,
    record: NormalizedKnowledgeRecord,
) -> KnowledgeSource:
    source = None
    if record.source_url:
        source = (
            session.query(KnowledgeSource)
            .filter(KnowledgeSource.source_url == record.source_url)
            .one_or_none()
        )

    source_metadata = {
        "crop": record.crop,
        "disease": record.disease,
        "title": record.title,
        "source_family": record.source_family,
        "record_format": record.record_format,
        "symptoms": list(record.symptoms),
        "causes_pathogen": record.causes_pathogen,
        "favorable_conditions": list(record.favorable_conditions),
        "management": list(record.management),
        "management_summary": _build_management_summary(record.management, record.raw_text),
        "evidence_summary": _build_evidence_summary(
            disease=record.disease,
            symptoms=record.symptoms,
            causes_pathogen=record.causes_pathogen,
            favorable_conditions=record.favorable_conditions,
        ),
        **record.metadata,
    }

    if source is None:
        source = KnowledgeSource(
            source_name=record.source_name,
            source_type=record.source_type,
            source_url=record.source_url,
            language=record.language,
            license_info=record.license_info,
            metadata_json=source_metadata,
        )
        session.add(source)
        session.flush()
        return source

    source.source_name = record.source_name
    source.source_type = record.source_type
    source.language = record.language
    source.license_info = record.license_info
    source.metadata_json = source_metadata
    source.updated_at = datetime.utcnow()
    session.flush()
    return source


def upsert_knowledge_chunks(
    session: Session,
    source: KnowledgeSource,
    chunks: list[KnowledgeChunkPayload],
    embedding_client: EmbeddingClient | None = None,
) -> int:
    session.query(KnowledgeBaseChunk).filter(
        KnowledgeBaseChunk.source_id == source.id
    ).delete(synchronize_session=False)
    session.flush()

    embeddings: list[list[float] | None]
    if embedding_client and chunks:
        embeddings = embedding_client.embed_texts([chunk.chunk_text for chunk in chunks])
    else:
        embeddings = [None] * len(chunks)

    for chunk, embedding in zip(chunks, embeddings):
        session.add(
            KnowledgeBaseChunk(
                source_id=source.id,
                crop=chunk.crop,
                disease=chunk.disease,
                title=chunk.title,
                chunk_text=chunk.chunk_text,
                chunk_index=chunk.chunk_index,
                language=chunk.language,
                metadata_json=chunk.metadata_json,
                embedding=embedding,
                updated_at=datetime.utcnow(),
            )
        )
    session.flush()
    return len(chunks)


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
        raw_items = re.split(r"(?:\n+|;|,|\u2022)", value)
    elif isinstance(value, dict):
        raw_items = [_normalize_text(item) for item in value.values()]
    else:
        raw_items = []
        for item in value if isinstance(value, (list, tuple, set)) else [value]:
            if isinstance(item, str):
                raw_items.extend(re.split(r"(?:\n+|;|,|\u2022)", item))
            else:
                raw_items.append(_normalize_text(item))

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        normalized = " ".join((item or "").strip().split())
        if not normalized:
            continue
        lowered = normalized.lower()
        if lowered not in seen:
            cleaned.append(normalized)
            seen.add(lowered)
    return cleaned


def _build_evidence_summary(
    *,
    disease: str,
    symptoms: list[str],
    causes_pathogen: str,
    favorable_conditions: list[str],
) -> str:
    parts = []
    if disease:
        parts.append(f"Reference disease: {disease}.")
    if symptoms:
        parts.append("Typical symptoms: " + "; ".join(symptoms[:4]) + ".")
    if causes_pathogen:
        parts.append(f"Cause or pathogen: {causes_pathogen}.")
    if favorable_conditions:
        parts.append("Favorable conditions: " + "; ".join(favorable_conditions[:3]) + ".")
    return " ".join(parts).strip()


def _build_management_summary(management: list[str], fallback_text: str) -> str:
    items = _clean_list(management)
    if not items:
        items = _extract_management_items(fallback_text)
    return "; ".join(items[:3])


def _extract_management_items(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text or "")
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
        "airflow",
        "drainage",
    }
    items = []
    for sentence in sentences:
        normalized = " ".join(sentence.strip().split())
        if normalized and any(keyword in normalized.lower() for keyword in keywords):
            items.append(normalized.rstrip("."))
    return _clean_list(items[:6])


def _compose_supporting_text(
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
        parts.append("Causes or pathogen: " + causes_pathogen)
    if favorable_conditions:
        parts.append("Favorable conditions: " + "; ".join(favorable_conditions))
    if management:
        parts.append("Management: " + "; ".join(management))
    return "\n".join(part for part in parts if part)
