"""Grounding tools used by the diagnosis agent.

These tools are intentionally narrow and observable. They exist to reduce
unsupported recommendations by letting the model acquire missing evidence rather
than hallucinating it inside a single prompt.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from core.agent.schemas import DiagnosisInput, ToolCall, ToolDefinition, ToolResult
from core.knowledge_base.retriever import KnowledgeBaseRetriever

try:
    from google import genai as google_genai
    from google.genai import types as genai_types
except Exception:
    google_genai = None
    genai_types = None

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
DEFAULT_KB_DIR = BACKEND_ROOT / "docs" / "knowledge_base"
ACTIVE_DIAGNOSIS_INPUT: ContextVar[DiagnosisInput | None] = ContextVar(
    "active_diagnosis_input",
    default=None,
)
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}
CROP_ALIASES = {
    "grape": "grape",
    "葡萄": "grape",
    "tomato": "tomato",
    "番茄": "tomato",
    "西红柿": "tomato",
    "cucumber": "cucumber",
    "黄瓜": "cucumber",
    "rice": "rice",
    "水稻": "rice",
    "稻": "rice",
}


class GroundingToolbox:
    """Registry and executor for evidence-gathering tools."""

    def __init__(
        self,
        *,
        kb_dir: str | None = None,
        web_search_provider: str | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        self.kb_dir = _resolve_project_path(
            kb_dir or os.getenv("AGRI_KB_DIR", str(DEFAULT_KB_DIR)),
            default=DEFAULT_KB_DIR,
        )
        self.web_search_provider = (
            web_search_provider or os.getenv("WEB_SEARCH_PROVIDER", "stub")
        ).lower()
        self.timeout_seconds = int(
            timeout_seconds or os.getenv("AGENT_TOOL_TIMEOUT_SECONDS", "10")
        )
        self.enable_vector_search = _env_flag("KB_ENABLE_VECTOR_SEARCH", True)
        self.enable_keyword_fallback = _env_flag("KB_ENABLE_KEYWORD_FALLBACK", True)
        self.enable_crop_filter = _env_flag("KB_ENABLE_CROP_FILTER", True)
        self.default_top_k = max(1, int(os.getenv("KB_TOP_K", "5")))
        self.min_similarity = float(os.getenv("KB_MIN_SIMILARITY", "0.2"))
        self.default_language = os.getenv("KB_DEFAULT_LANGUAGE", "zh")
        self.embedding_provider = os.getenv("EMBEDDING_PROVIDER", "gemini").lower()
        self.query_generation_model = os.getenv(
            "KB_QUERY_GENERATION_MODEL",
            os.getenv("DIAGNOSIS_MODEL", "gemini-2.5-flash"),
        )
        self.query_max_chars = max(32, int(os.getenv("KB_QUERY_MAX_CHARS", "160")))
        self._kb_chunks: list[dict[str, Any]] | None = None
        self._retriever = KnowledgeBaseRetriever(
            embedding_provider=self.embedding_provider,
            keyword_chunk_loader=self._load_kb_chunks,
            query_generator=self._generate_retrieval_query_from_images,
            vector_search_enabled=self.enable_vector_search,
            keyword_fallback_enabled=self.enable_keyword_fallback,
            min_similarity=self.min_similarity,
            default_language=self.default_language,
            crop_filter_enabled=self.enable_crop_filter,
        )

    def available_tools(self, payload: DiagnosisInput) -> list[ToolDefinition]:
        """Return only the tools that should be visible for the current request."""

        tools = [
            ToolDefinition(
                name="search_agri_knowledge_base",
                description=(
                    "Search a curated agriculture knowledge base for crop disease references, "
                    "diagnostic evidence, favorable conditions, differential clues, and management guidance."
                ),
                parameters={
                    "query": "Short agronomy-oriented query, ideally in English.",
                    "top_k": "Optional result count up to 5.",
                },
                when_to_use=(
                    "Use when disease interpretation, differential diagnosis, environmental risk analysis, or management advice needs grounded agriculture evidence."
                ),
            ),
            ToolDefinition(
                name="search_web_agriculture",
                description=(
                    "Search external agriculture-oriented web snippets through a pluggable provider."
                ),
                parameters={
                    "query": "Short agriculture query, ideally in English.",
                    "top_k": "Optional result count up to 5.",
                },
                when_to_use=(
                    "Use when recommendations are time-sensitive, region-sensitive, or need broader validation."
                ),
            ),
        ]

        if payload.has_coordinates():
            tools.insert(
                0,
                ToolDefinition(
                    name="get_weather_history",
                    description=(
                        "Retrieve a concise recent weather summary for the case location."
                    ),
                    parameters={
                        "lat": "Latitude for the crop location.",
                        "lon": "Longitude for the crop location.",
                    },
                    when_to_use=(
                        "Use when disease risk depends on moisture, rainfall, or temperature conditions."
                    ),
                ),
            )
        return tools

    async def execute_tool(self, tool_call: ToolCall, payload: DiagnosisInput) -> ToolResult:
        """Execute a supported tool call and return a normalized observation."""

        token = ACTIVE_DIAGNOSIS_INPUT.set(payload)
        try:
            arguments = tool_call.arguments
            if tool_call.tool_name == "get_weather_history":
                lat = arguments.lat if arguments.lat is not None else payload.lat
                lon = arguments.lon if arguments.lon is not None else payload.lng
                return await self.get_weather_history(lat=lat, lon=lon)
            if tool_call.tool_name == "search_web_agriculture":
                return await self.search_web_agriculture(
                    query=str(arguments.query or ""),
                    top_k=3 if arguments.top_k is None else int(arguments.top_k),
                )
            if tool_call.tool_name == "search_agri_knowledge_base":
                return await self.search_agri_knowledge_base(
                    query=str(arguments.query or ""),
                    top_k=self.default_top_k if arguments.top_k is None else int(arguments.top_k),
                )

            return ToolResult(
                tool_name=tool_call.tool_name,
                status="failed",
                summary=f"Unsupported tool requested: {tool_call.tool_name}",
                error="unsupported_tool",
            )
        finally:
            ACTIVE_DIAGNOSIS_INPUT.reset(token)

    async def get_weather_history(self, *, lat: float | None, lon: float | None) -> ToolResult:
        """Fetch structured weather context for environmental grounding."""

        if lat is None or lon is None:
            return ToolResult(
                tool_name="get_weather_history",
                status="unavailable",
                summary="Weather history is unavailable because the request has no coordinates.",
                error="missing_coordinates",
            )

        started = time.perf_counter()
        api_url = "https://archive-api.open-meteo.com/v1/archive"
        end_date = datetime.now().strftime("%Y-%m-%d")
        start_date = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
            "daily": ["temperature_2m_mean", "rain_sum"],
            "timezone": "auto",
        }
        try:
            async with httpx.AsyncClient(timeout=float(self.timeout_seconds)) as client:
                response = await client.get(api_url, params=params)
            response.raise_for_status()
            data = response.json()
            temps = [
                value
                for value in data.get("daily", {}).get("temperature_2m_mean", [])
                if value is not None
            ]
            rains = [
                value
                for value in data.get("daily", {}).get("rain_sum", [])
                if value is not None
            ]
            avg_temp = round(sum(temps) / len(temps), 1) if temps else None
            total_rain = round(sum(rains), 1) if rains else 0.0
            summary = (
                f"Past 7 days weather: average {avg_temp if avg_temp is not None else 'N/A'}°C, "
                f"total rainfall {total_rain:.1f}mm."
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ToolResult(
                tool_name="get_weather_history",
                status="success",
                summary=summary,
                output={
                    "start_date": start_date,
                    "end_date": end_date,
                    "average_temperature_c": avg_temp,
                    "total_rainfall_mm": total_rain,
                    "summary": summary,
                },
                latency_ms=latency_ms,
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return ToolResult(
                tool_name="get_weather_history",
                status="failed",
                summary="Weather history request failed.",
                error=str(exc),
                latency_ms=latency_ms,
            )

    async def search_web_agriculture(self, *, query: str, top_k: int = 3) -> ToolResult:
        """Return normalized web search snippets or a truthful unavailable response."""

        clean_query = query.strip()
        if not clean_query:
            return ToolResult(
                tool_name="search_web_agriculture",
                status="failed",
                summary="Web search requires a non-empty query.",
                error="missing_query",
            )

        if self.web_search_provider == "stub":
            return ToolResult(
                tool_name="search_web_agriculture",
                status="unavailable",
                summary=(
                    "No live web search provider is configured, so the system returned an empty but truthful result."
                ),
                output={"provider": "stub", "query": clean_query, "results": []},
            )

        return ToolResult(
            tool_name="search_web_agriculture",
            status="unavailable",
            summary=(
                f"Web search provider '{self.web_search_provider}' is configured but not implemented yet."
            ),
            output={"provider": self.web_search_provider, "query": clean_query, "results": []},
            error="provider_not_implemented",
        )

    async def search_agri_knowledge_base(
        self,
        *,
        query: str,
        top_k: int | None = None,
        payload: DiagnosisInput | None = None,
    ) -> ToolResult:
        """Search the agriculture knowledge base with vector search and safe fallback."""

        import traceback

        runtime_payload = payload or ACTIVE_DIAGNOSIS_INPUT.get()
        clean_query = " ".join((query or "").strip().split())

        print("\n[KB TOOL] ===== search_agri_knowledge_base called =====")
        print("[KB TOOL] raw query =", repr(query))
        print("[KB TOOL] clean_query =", repr(clean_query))
        print("[KB TOOL] top_k =", top_k)
        print("[KB TOOL] default_top_k =", self.default_top_k)
        print("[KB TOOL] runtime_payload exists =", runtime_payload is not None)
        if runtime_payload is not None:
            print("[KB TOOL] payload.plant_name =", repr(getattr(runtime_payload, "plant_name", None)))
            print("[KB TOOL] payload.lang =", repr(getattr(runtime_payload, "lang", None)))
            print("[KB TOOL] payload.notes exists =", bool(getattr(runtime_payload, "notes", None)))
        print("[KB TOOL] default_language =", repr(self.default_language))
        print("[KB TOOL] ==========================================\n")

        if not clean_query and runtime_payload is None:
            print("[KB TOOL] missing query and no runtime payload -> failed")
            return ToolResult(
                tool_name="search_agri_knowledge_base",
                status="failed",
                summary="Knowledge-base search requires a non-empty query.",
                error="missing_query",
            )

        limit = max(1, min(int(top_k or self.default_top_k), 10))
        print("[KB TOOL] effective limit =", limit)

        try:
            retrieval_result = await self._retriever.search(
                query=clean_query,
                top_k=limit,
                crop=None,
                language=getattr(runtime_payload, "lang", None) if runtime_payload else self.default_language,
                payload=runtime_payload,
            )

            print("\n[KB TOOL] ===== retriever returned =====")
            print("[KB TOOL] retrieval_result.query =", repr(retrieval_result.query))
            print("[KB TOOL] retrieval_result.query_source =", repr(retrieval_result.query_source))
            print("[KB TOOL] retrieval_result.crop_filter =", repr(retrieval_result.crop_filter))
            print("[KB TOOL] retrieval_result.search_mode =", repr(retrieval_result.search_mode))
            print("[KB TOOL] retrieval_result.result_count =", len(retrieval_result.results or []))
            print("[KB TOOL] retrieval_result.summary =", repr(retrieval_result.summary))
            print("[KB TOOL] retrieval_result.error =", repr(retrieval_result.error))
            if retrieval_result.results:
                for idx, item in enumerate(retrieval_result.results[:3], start=1):
                    print(
                        f"[KB TOOL] result[{idx}] title={item.get('title')!r} "
                        f"score={item.get('similarity_score', item.get('score'))!r}"
                    )
            print("[KB TOOL] =============================\n")

            summary = self._build_kb_tool_summary(retrieval_result)
            print("[KB TOOL] final summary =", repr(summary))
            kb_output = _build_kb_tool_output(
                query=retrieval_result.query,
                query_source=retrieval_result.query_source,
                crop_filter=retrieval_result.crop_filter,
                search_mode=retrieval_result.search_mode,
                results=retrieval_result.results,
            )

            return ToolResult(
                tool_name="search_agri_knowledge_base",
                status="success",
                summary=summary,
                output=kb_output,
            )

        except Exception as exc:
            print("\n[KB TOOL] !!!!! exception in vector retrieval path !!!!!")
            print("[KB TOOL] exception =", repr(exc))
            traceback.print_exc()

            fallback_query = clean_query or (
                getattr(runtime_payload, "plant_name", "") if runtime_payload else ""
            )
            fallback_crop = (
                self._infer_crop(getattr(runtime_payload, "plant_name", "")) if runtime_payload else None
            )

            print("[KB TOOL] fallback_query =", repr(fallback_query))
            print("[KB TOOL] fallback_crop =", repr(fallback_crop))

            legacy_results = self._legacy_keyword_search(
                query=fallback_query,
                top_k=limit,
                crop_filter=fallback_crop,
            )

            print("[KB TOOL] legacy_result_count =", len(legacy_results or []))

            if legacy_results:
                fallback_summary = _build_kb_summary_text(
                    search_mode="emergency-keyword-fallback",
                    query=fallback_query,
                    crop_filter=fallback_crop,
                    results=legacy_results,
                )
                print("[KB TOOL] fallback summary =", repr(fallback_summary))
                fallback_output = _build_kb_tool_output(
                    query=fallback_query,
                    query_source="emergency keyword fallback",
                    crop_filter=fallback_crop,
                    search_mode="keyword-fallback",
                    results=legacy_results,
                )

                return ToolResult(
                    tool_name="search_agri_knowledge_base",
                    status="success",
                    summary=fallback_summary,
                    output=fallback_output,
                )

            print("[KB TOOL] no fallback results available -> failed")
            return ToolResult(
                tool_name="search_agri_knowledge_base",
                status="failed",
                summary="Knowledge-base search failed and no fallback results were available.",
                output={"query": fallback_query, "results": []},
                error=str(exc),
            )

    def _load_kb_chunks(self) -> list[dict[str, Any]]:
        if self._kb_chunks is not None:
            return self._kb_chunks

        chunks: list[dict[str, Any]] = []
        if not self.kb_dir.exists():
            self._kb_chunks = chunks
            return chunks

        for path in sorted(self.kb_dir.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".json"}:
                continue
            raw_text = _read_text_file(path)
            if not raw_text:
                continue

            title = _extract_title(raw_text, path.stem)
            relative_path = path.relative_to(self.kb_dir)
            for chunk in _split_into_chunks(raw_text):
                cleaned_chunk = chunk.strip()
                if len(cleaned_chunk) < 40:
                    continue
                tokens = _tokenize(cleaned_chunk)
                if not tokens:
                    continue
                chunks.append(
                    {
                        "title": title,
                        "snippet": cleaned_chunk[:360],
                        "url": f"kb://{relative_path.as_posix()}",
                        "source_url": f"kb://{relative_path.as_posix()}",
                        "source": relative_path.as_posix(),
                        "source_type": "knowledge_base",
                        "source_family": "legacy_docs",
                        "crop": self._infer_crop(f"{title}\n{cleaned_chunk}\n{relative_path.as_posix()}"),
                        "disease": _infer_disease_from_text(f"{title}\n{cleaned_chunk}"),
                        "symptoms": _extract_field_list(cleaned_chunk, field_names=("symptoms", "signs")),
                        "favorable_conditions": _extract_field_list(
                            cleaned_chunk,
                            field_names=("favorable conditions", "favourable conditions", "conditions"),
                        ),
                        "management": _extract_management_sentences(cleaned_chunk),
                        "causes_pathogen": _extract_field_text(
                            cleaned_chunk,
                            field_names=("pathogen", "cause", "causal agent"),
                        ),
                        "tokens": tokens,
                    }
                )

        self._kb_chunks = chunks
        return chunks

    def _legacy_keyword_search(
        self,
        *,
        query: str,
        top_k: int,
        crop_filter: str | None,
    ) -> list[dict[str, Any]]:
        clean_query = " ".join((query or "").strip().split())
        if not clean_query:
            return []

        chunks = self._load_kb_chunks()
        if not chunks:
            return []

        query_tokens = _tokenize(clean_query)
        scored_results: list[tuple[int, dict[str, Any]]] = []
        for chunk in chunks:
            if crop_filter and chunk.get("crop") and chunk.get("crop") != crop_filter:
                continue
            score = _score_tokens(query_tokens, set(chunk.get("tokens") or []))
            if score > 0:
                scored_results.append((score, chunk))

        scored_results.sort(key=lambda item: item[0], reverse=True)
        results = []
        for score, chunk in scored_results[:top_k]:
            normalized_score = round(float(score), 4)
            management_summary = "; ".join(chunk.get("management", [])[:3])
            evidence_summary = _build_legacy_evidence_summary(chunk)
            disease = _normalize_disease_label(
                chunk.get("disease", ""),
                fallback_title=chunk["title"],
            )
            diagnostic_evidence = _build_local_diagnostic_evidence(
                disease=disease,
                key_symptoms=chunk.get("symptoms", [])[:3],
                favorable_conditions=chunk.get("favorable_conditions", []),
                management_summary=management_summary,
                source=chunk["source"],
                source_url=chunk.get("source_url", chunk["url"]),
                similarity_score=normalized_score,
                evidence_summary=evidence_summary,
            )
            results.append(
                {
                    "title": chunk["title"],
                    "snippet": chunk["snippet"],
                    "url": chunk["url"],
                    "source_url": chunk.get("source_url", chunk["url"]),
                    "source": chunk["source"],
                    "source_type": chunk.get("source_type", "knowledge_base"),
                    "similarity_score": normalized_score,
                    "score": normalized_score,
                    "crop": chunk.get("crop", ""),
                    "disease": disease,
                    "reference_symptoms": chunk.get("symptoms", [])[:4],
                    "causes_pathogen": chunk.get("causes_pathogen", ""),
                    "matched_symptoms": chunk.get("symptoms", [])[:3],
                    "favorable_conditions": chunk.get("favorable_conditions", []),
                    "management_summary": management_summary,
                    "evidence_summary": evidence_summary,
                    "diagnostic_evidence": diagnostic_evidence,
                    "evidence_card": _build_local_evidence_card(diagnostic_evidence),
                    "knowledge_summary": _build_kb_result_brief(
                        {
                            "title": chunk["title"],
                            "source": chunk["source"],
                            "disease": disease,
                            "matched_symptoms": chunk.get("symptoms", [])[:3],
                            "favorable_conditions": chunk.get("favorable_conditions", []),
                            "management_summary": management_summary,
                            "similarity_score": normalized_score,
                        }
                    ),
                }
            )
        return results

    def _infer_crop(self, text: str) -> str | None:
        lowered = (text or "").strip().lower()
        for alias, canonical in CROP_ALIASES.items():
            if alias.lower() in lowered:
                return canonical
        return None

    async def _generate_retrieval_query_from_images(
        self,
        payload: DiagnosisInput,
    ) -> str | None:
        if not payload or not payload.image_paths:
            return None
        if google_genai is None or genai_types is None:
            return None

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return None

        return await asyncio.to_thread(self._generate_retrieval_query_sync, payload, api_key)

    def _generate_retrieval_query_sync(
        self,
        payload: DiagnosisInput,
        api_key: str,
    ) -> str | None:
        if google_genai is None or genai_types is None:
            return None

        client = google_genai.Client(api_key=api_key)
        uploaded_files = []
        try:
            image_parts = []
            for image_path in payload.image_paths:
                resolved_path = _resolve_existing_image_path(image_path)
                if resolved_path is None:
                    continue
                uploaded_file = client.files.upload(file=str(resolved_path))
                uploaded_files.append(uploaded_file)
                image_parts.append(uploaded_file)

            if not image_parts:
                return None

            prompt = (
                "You are generating a retrieval query for an agriculture knowledge base.\n"
                "Return one short English query only, no markdown, no JSON, no explanation.\n"
                "Keep it under 16 words and include crop, dominant visible symptoms, and probable disease direction.\n"
                "Prefer a query like: crop + symptom words + likely pathogen or disease family.\n"
                f"Plant hint: {payload.plant_name or 'unknown'}\n"
                f"User language: {payload.lang or 'zh'}"
            )
            response = client.models.generate_content(
                model=self.query_generation_model,
                contents=image_parts + [prompt],
                config=genai_types.GenerateContentConfig(temperature=0.1),
            )
            generated_text = _clean_generated_query(getattr(response, "text", "") or "")
            if not generated_text:
                return None
            return generated_text[: self.query_max_chars]
        except Exception:
            return None
        finally:
            for uploaded_file in uploaded_files:
                try:
                    client.files.delete(name=uploaded_file.name)
                except Exception:
                    pass

    def _build_kb_tool_summary(self, retrieval_result) -> str:
        results = retrieval_result.results if isinstance(retrieval_result.results, list) else []
        return _build_kb_summary_text(
            search_mode=retrieval_result.search_mode,
            query=retrieval_result.query,
            crop_filter=retrieval_result.crop_filter,
            results=results,
        )


def _build_kb_result_brief(result: dict[str, Any]) -> str:
    evidence = result.get("diagnostic_evidence") if isinstance(result.get("diagnostic_evidence"), dict) else {}
    title = _normalize_brief_text(result.get("title") or "Untitled reference")
    source = _normalize_brief_text(result.get("source") or evidence.get("source") or "knowledge source")
    disease = _normalize_disease_label(
        evidence.get("disease") or result.get("disease") or title,
        fallback_title=title,
    )
    symptom_bits = _clean_brief_list(
        evidence.get("key_symptoms")
        or result.get("matched_symptoms")
        or result.get("reference_symptoms")
    )
    risk_bits = _clean_brief_list(
        evidence.get("conditions") or result.get("favorable_conditions")
    )
    management_summary = _truncate_text(
        _normalize_brief_text(
            evidence.get("management") or result.get("management_summary") or ""
        ),
        160,
    )
    score = result.get("similarity_score", result.get("score", evidence.get("similarity")))

    parts = [f"title={title}", f"source={source}", f"disease={disease}"]
    if symptom_bits:
        parts.append("symptoms=" + ", ".join(str(item) for item in symptom_bits[:3]))
    if risk_bits:
        parts.append("risk=" + ", ".join(str(item) for item in risk_bits[:2]))
    if management_summary:
        parts.append("management=" + management_summary)
    if score not in (None, ""):
        parts.append(f"similarity={score}")
    return "; ".join(part for part in parts if part)


def _build_kb_summary_text(
    *,
    search_mode: str,
    query: str,
    crop_filter: str | None,
    results: list[dict[str, Any]],
) -> str:
    if not results:
        return (
            f"{search_mode} knowledge search found no disease-specific external evidence "
            f"for '{query}'."
        )

    crop = str(results[0].get("crop") or crop_filter or "unknown crop").strip()
    reference_bits = [_build_kb_result_brief(item) for item in results[:3]]
    return (
        f"{search_mode} knowledge search for '{query}' on {crop} found {len(results)} "
        "grounded reference(s). Evidence: "
        + " || ".join(bit for bit in reference_bits if bit)
    )


def _build_kb_tool_output(
    *,
    query: str,
    query_source: str,
    crop_filter: str | None,
    search_mode: str,
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    evidence_items = _build_kb_evidence_items(results)
    return {
        "query": query,
        "query_source": query_source,
        "crop_filter": crop_filter,
        "search_mode": search_mode,
        "result_count": len(results),
        "result_highlights": [item["highlight"] for item in evidence_items if item.get("highlight")],
        "top_sources": _build_kb_top_sources(results),
        "knowledge_evidence_items": evidence_items,
        "knowledge_evidence_block": _build_kb_evidence_block(evidence_items),
        "results": results,
    }


def _build_kb_top_sources(results: list[dict[str, Any]], *, limit: int = 3) -> list[dict[str, Any]]:
    top_sources = []
    for item in results[:limit]:
        top_sources.append(
            {
                "title": item.get("title", ""),
                "source": item.get("source", ""),
                "source_url": item.get("source_url", ""),
                "disease": item.get("disease", ""),
                "matched_symptoms": item.get("matched_symptoms", []),
                "favorable_conditions": item.get("favorable_conditions", []),
                "management_summary": item.get("management_summary", ""),
                "evidence_summary": item.get("evidence_summary", ""),
                "similarity_score": item.get("similarity_score", item.get("score")),
            }
        )
    return top_sources


def _build_kb_evidence_items(
    results: list[dict[str, Any]],
    *,
    limit: int = 3,
) -> list[dict[str, Any]]:
    evidence_items = []
    for item in results[:limit]:
        evidence = item.get("diagnostic_evidence") if isinstance(item.get("diagnostic_evidence"), dict) else {}
        evidence_item = {
            "title": _normalize_brief_text(item.get("title") or "Untitled reference"),
            "source": _normalize_brief_text(item.get("source") or evidence.get("source")),
            "source_url": _normalize_brief_text(item.get("source_url") or evidence.get("source_url")),
            "disease": _normalize_disease_label(
                evidence.get("disease") or item.get("disease") or item.get("title"),
                fallback_title=str(item.get("title") or ""),
            ),
            "key_symptoms": _clean_brief_list(
                evidence.get("key_symptoms")
                or item.get("matched_symptoms")
                or item.get("reference_symptoms")
            )[:4],
            "conditions": _clean_brief_list(
                evidence.get("conditions") or item.get("favorable_conditions")
            )[:3],
            "management": _truncate_text(
                _normalize_brief_text(
                    evidence.get("management") or item.get("management_summary")
                ),
                220,
            ),
            "evidence_summary": _normalize_brief_text(
                evidence.get("evidence_summary") or item.get("evidence_summary")
            ),
            "similarity_score": item.get(
                "similarity_score",
                item.get("score", evidence.get("similarity")),
            ),
        }
        evidence_item["highlight"] = _build_kb_result_brief(
            {
                "title": evidence_item["title"],
                "source": evidence_item["source"],
                "disease": evidence_item["disease"],
                "matched_symptoms": evidence_item["key_symptoms"],
                "favorable_conditions": evidence_item["conditions"],
                "management_summary": evidence_item["management"],
                "similarity_score": evidence_item["similarity_score"],
            }
        )
        evidence_items.append(evidence_item)
    return evidence_items


def _build_kb_evidence_block(evidence_items: list[dict[str, Any]]) -> str:
    if not evidence_items:
        return ""

    blocks = []
    for index, item in enumerate(evidence_items, start=1):
        lines = [f"{index}. Disease: {item.get('disease') or 'unknown'}"]
        if item.get("key_symptoms"):
            lines.append("Key symptoms: " + "; ".join(item["key_symptoms"][:3]))
        if item.get("conditions"):
            lines.append("Conditions: " + "; ".join(item["conditions"][:3]))
        if item.get("management"):
            lines.append(f"Management: {item['management']}")
        if item.get("source"):
            source_line = f"Source: {item['title']} [{item['source']}]"
            if item.get("source_url"):
                source_line += f" ({item['source_url']})"
            lines.append(source_line)
        if item.get("similarity_score") not in (None, ""):
            lines.append(f"Similarity: {item['similarity_score']}")
        if item.get("evidence_summary"):
            lines.append(f"Evidence summary: {item['evidence_summary']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _normalize_brief_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return " ".join(value.strip().split())
    if isinstance(value, (list, tuple, set)):
        return "; ".join(_normalize_brief_text(item) for item in value if _normalize_brief_text(item))
    return str(value).strip()


def _clean_brief_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw_items = re.split(r"(?:\n+|;|,|\u2022)", value)
    elif isinstance(value, (list, tuple, set)):
        raw_items = [str(item) for item in value]
    else:
        raw_items = [str(value)]

    cleaned = []
    seen = set()
    for item in raw_items:
        normalized = " ".join(item.strip().split())
        lowered = normalized.lower()
        if normalized and lowered not in seen:
            cleaned.append(normalized)
            seen.add(lowered)
    return cleaned


def _truncate_text(text: str, max_chars: int) -> str:
    normalized = _normalize_brief_text(text)
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max_chars - 3].rstrip() + "..."


def _normalize_disease_label(value: Any, *, fallback_title: str = "") -> str:
    raw = _normalize_brief_text(value) or _normalize_brief_text(fallback_title)
    if not raw:
        return ""
    cleaned = re.sub(
        r"\b(reference|factsheet|fact sheet|guide|knowledge bank|article|entry|record)\b",
        " ",
        raw,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:;,.")
    return cleaned.lower()


def _build_local_diagnostic_evidence(
    *,
    disease: str,
    key_symptoms: list[str],
    favorable_conditions: list[str],
    management_summary: str,
    source: str,
    source_url: str,
    similarity_score: float,
    evidence_summary: str,
) -> dict[str, Any]:
    return {
        "disease": disease,
        "key_symptoms": _clean_brief_list(key_symptoms)[:4],
        "conditions": _clean_brief_list(favorable_conditions)[:3],
        "management": _normalize_brief_text(management_summary),
        "source": _normalize_brief_text(source),
        "source_url": _normalize_brief_text(source_url),
        "similarity": round(float(similarity_score or 0.0), 4),
        "evidence_summary": _normalize_brief_text(evidence_summary),
    }


def _build_local_evidence_card(evidence: dict[str, Any]) -> str:
    if not isinstance(evidence, dict):
        return ""

    lines = []
    if evidence.get("disease"):
        lines.append(f"Disease: {evidence['disease']}")
    if evidence.get("key_symptoms"):
        lines.append("Key symptoms: " + "; ".join(evidence["key_symptoms"][:3]))
    if evidence.get("conditions"):
        lines.append("Conditions: " + "; ".join(evidence["conditions"][:3]))
    if evidence.get("management"):
        lines.append(f"Management: {evidence['management']}")
    if evidence.get("source"):
        lines.append(f"Source: {evidence['source']}")
    if evidence.get("source_url"):
        lines.append(f"Source URL: {evidence['source_url']}")
    if evidence.get("similarity") not in (None, ""):
        lines.append(f"Similarity: {evidence['similarity']}")
    if evidence.get("evidence_summary"):
        lines.append(f"Evidence summary: {evidence['evidence_summary']}")
    return "\n".join(lines)


def _resolve_project_path(path_value: str | Path, *, default: Path) -> Path:
    candidate = Path(path_value)
    possible_paths = [
        candidate,
        BACKEND_ROOT / candidate,
        PROJECT_ROOT / candidate,
        default,
    ]
    for path in possible_paths:
        if path.exists():
            return path.resolve()
    return default.resolve()


def _resolve_existing_image_path(path_value: str | Path) -> Path | None:
    candidate = Path(path_value)
    possible_paths = [
        candidate,
        BACKEND_ROOT / candidate,
        PROJECT_ROOT / candidate,
    ]
    for path in possible_paths:
        if path.exists():
            return path.resolve()
    return None


def _clean_generated_query(text: str) -> str:
    cleaned = " ".join((text or "").replace("\n", " ").strip().split())
    cleaned = cleaned.strip("\"'`")
    return cleaned


def _env_flag(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _read_text_file(path: Path) -> str:
    if path.suffix.lower() == ".json":
        try:
            return json.dumps(
                json.loads(path.read_text(encoding="utf-8")),
                ensure_ascii=False,
                indent=2,
            )
        except Exception:
            return path.read_text(encoding="utf-8", errors="ignore")
    return path.read_text(encoding="utf-8", errors="ignore")


def _extract_title(text: str, default: str) -> str:
    for line in text.splitlines():
        if line.strip().startswith("#"):
            return line.lstrip("# ").strip()
    return default.replace("_", " ").title()


def _split_into_chunks(text: str) -> list[str]:
    sections = re.split(r"\n\s*\n", text)
    return [section.strip() for section in sections if section.strip()]


def _tokenize(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-zA-Z][a-zA-Z0-9_-]+", (text or "").lower())
        if token not in STOPWORDS and len(token) > 2
    }


def _score_tokens(query_tokens: set[str], chunk_tokens: set[str]) -> int:
    if not query_tokens or not chunk_tokens:
        return 0
    return len(query_tokens & chunk_tokens)


def _extract_field_text(text: str, *, field_names: tuple[str, ...]) -> str:
    for field_name in field_names:
        pattern = rf"{re.escape(field_name)}\s*[:：]\s*(.+)"
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return " ".join(match.group(1).strip().split())
    return ""


def _extract_field_list(text: str, *, field_names: tuple[str, ...]) -> list[str]:
    value = _extract_field_text(text, field_names=field_names)
    if not value:
        return []
    parts = re.split(r"(?:;|,|\n|\u2022)", value)
    return [" ".join(part.strip().split()) for part in parts if part.strip()]


def _extract_management_sentences(text: str) -> list[str]:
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
    return items[:5]


def _infer_disease_from_text(text: str) -> str:
    lowered = (text or "").lower()
    for crop in set(CROP_ALIASES.values()):
        lowered = lowered.replace(crop, " ")
    title_like = re.split(r"[\n:]", lowered, maxsplit=1)[0].strip(" -;,.")
    return " ".join(title_like.split())[:80]


def _build_legacy_evidence_summary(chunk: dict[str, Any]) -> str:
    parts = []
    disease = str(chunk.get("disease") or "").strip()
    symptoms = chunk.get("symptoms") or []
    conditions = chunk.get("favorable_conditions") or []
    if disease:
        parts.append(f"Reference disease: {disease}.")
    if symptoms:
        parts.append("Symptoms: " + "; ".join(symptoms[:3]) + ".")
    if conditions:
        parts.append("Risk conditions: " + "; ".join(conditions[:3]) + ".")
    return " ".join(parts).strip()


def _build_emergency_fallback_summary(*, query: str, results: list[dict[str, Any]]) -> str:
    if not results:
        return f"Emergency keyword fallback found no useful reference for '{query}'."
    top_result = results[0]
    disease = str(top_result.get("disease") or top_result.get("title") or "reference").strip()
    source = str(top_result.get("source") or "legacy knowledge base").strip()
    return (
        f"Emergency keyword fallback returned {len(results)} reference(s) for '{query}'; "
        f"top hit suggests {disease} from {source}."
    )
