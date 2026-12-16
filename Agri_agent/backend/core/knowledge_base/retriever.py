"""Semantic-first knowledge-base retriever with structured evidence output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from sqlalchemy import desc, inspect
from sqlalchemy.exc import SQLAlchemyError

from core.agent.schemas import DiagnosisInput
from core.embeddings import (
    EmbeddingClient,
    EmbeddingClientError,
    EmbeddingProviderUnavailable,
    create_embedding_client,
)
from database.connection import SessionLocal, engine
from database.models import (
    PGVECTOR_SQLALCHEMY_AVAILABLE,
    KnowledgeBaseChunk,
    KnowledgeSource,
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

GRAPE_DISEASE_HINTS = {
    "leaf spot": {"leaf", "spot", "brown", "necrosis", "lesion"},
    "downy mildew": {"downy", "mildew", "yellow", "oil", "humid"},
    "anthracnose": {"anthracnose", "sunken", "dark", "lesion"},
    "black rot": {"black", "rot", "brown", "halo", "spot"},
}


@dataclass(slots=True)
class GeneratedQueryResult:
    query: str
    query_source: str


@dataclass(slots=True)
class RetrievalResult:
    query: str
    query_source: str
    crop_filter: str | None
    results: list[dict[str, Any]] = field(default_factory=list)
    search_mode: str = "empty"
    summary: str = ""
    error: str | None = None


class VectorSearchUnavailable(RuntimeError):
    """Raised when vector search cannot run and a fallback should be used."""


class KnowledgeBaseRetriever:
    """Unified vector-first retriever used by `search_agri_knowledge_base`."""

    def __init__(
        self,
        *,
        embedding_provider: str | None = None,
        embedding_client: EmbeddingClient | None = None,
        keyword_chunk_loader: Callable[[], list[dict[str, Any]]] | None = None,
        query_generator: Callable[[DiagnosisInput], Awaitable[str | None]] | None = None,
        vector_search_enabled: bool = True,
        keyword_fallback_enabled: bool = True,
        min_similarity: float = 0.2,
        default_language: str = "zh",
        crop_filter_enabled: bool = True,
    ) -> None:
        self.embedding_provider = (embedding_provider or "gemini").strip().lower()
        self.embedding_client = embedding_client
        self.keyword_chunk_loader = keyword_chunk_loader
        self.query_generator = query_generator
        self.vector_search_enabled = bool(vector_search_enabled)
        self.keyword_fallback_enabled = bool(keyword_fallback_enabled)
        self.min_similarity = float(min_similarity)
        self.default_language = default_language or "zh"
        self.crop_filter_enabled = bool(crop_filter_enabled)

    async def search(
        self,
        query: str,
        *,
        top_k: int,
        crop: str | None,
        language: str | None,
        payload: DiagnosisInput | None,
    ) -> RetrievalResult:
        effective_query = await self._build_effective_query(query, payload)
        crop_filter = crop or self._infer_crop(effective_query.query, payload)
        normalized_language = _normalize_language(
            language or getattr(payload, "lang", None) or self.default_language
        )
        limit = max(1, min(int(top_k or 5), 10))

        if not effective_query.query:
            return RetrievalResult(
                query="",
                query_source=effective_query.query_source,
                crop_filter=crop_filter,
                results=[],
                search_mode="empty",
                summary="Knowledge-base search skipped because no retrieval query could be built.",
            )

        vector_error: str | None = None
        if self.vector_search_enabled:
            try:
                vector_results = self._vector_search(
                    query=effective_query.query,
                    top_k=limit,
                    crop=crop_filter,
                    language=normalized_language,
                    payload=payload,
                    min_similarity=self.min_similarity,
                )
                if vector_results:
                    return RetrievalResult(
                        query=effective_query.query,
                        query_source=effective_query.query_source,
                        crop_filter=crop_filter,
                        results=vector_results,
                        search_mode="vector",
                        summary=(
                            f"Retrieved {len(vector_results)} structured agriculture reference(s) "
                            f"via vector search for query '{effective_query.query}'."
                        ),
                    )
                vector_error = "no_vector_matches"
            except VectorSearchUnavailable as exc:
                vector_error = str(exc)

        if self.keyword_fallback_enabled:
            keyword_results = self._keyword_fallback_search(
                query=effective_query.query,
                top_k=limit,
                crop=crop_filter,
                payload=payload,
            )
            if keyword_results:
                detail = f" after {vector_error}" if vector_error else ""
                return RetrievalResult(
                    query=effective_query.query,
                    query_source=effective_query.query_source,
                    crop_filter=crop_filter,
                    results=keyword_results,
                    search_mode="keyword-fallback",
                    summary=(
                        f"Retrieved {len(keyword_results)} structured agriculture reference(s) "
                        f"via keyword fallback{detail} for query '{effective_query.query}'."
                    ),
                )
            detail = f" after {vector_error}" if vector_error else ""
            return RetrievalResult(
                query=effective_query.query,
                query_source=effective_query.query_source,
                crop_filter=crop_filter,
                results=[],
                search_mode="keyword-fallback",
                error=vector_error,
                summary=(
                    f"No relevant agriculture references matched query "
                    f"'{effective_query.query}' via keyword fallback{detail}."
                ),
            )

        return RetrievalResult(
            query=effective_query.query,
            query_source=effective_query.query_source,
            crop_filter=crop_filter,
            results=[],
            search_mode="vector",
            error=vector_error,
            summary=f"No relevant agriculture references matched query '{effective_query.query}'.",
        )

    async def _build_effective_query(
        self,
        query: str,
        payload: DiagnosisInput | None,
    ) -> GeneratedQueryResult:
        clean_query = _normalize_query(query)
        if clean_query and not _query_is_weak(clean_query):
            return GeneratedQueryResult(query=clean_query, query_source="tool-argument")

        if payload and payload.notes.strip():
            contextual_query = _compose_contextual_query(clean_query, payload)
            if contextual_query:
                if clean_query:
                    return GeneratedQueryResult(
                        query=contextual_query,
                        query_source="tool-argument enriched with notes",
                    )
                return GeneratedQueryResult(
                    query=contextual_query,
                    query_source="user-notes fallback query",
                )

        if payload and not payload.notes.strip() and payload.image_paths and self.query_generator:
            try:
                generated_query = _normalize_query(await self.query_generator(payload))
            except Exception:
                generated_query = ""
            if generated_query:
                return GeneratedQueryResult(
                    query=generated_query,
                    query_source="model-generated retrieval query",
                )

        if clean_query:
            return GeneratedQueryResult(query=clean_query, query_source="tool-argument")

        plant_name = _normalize_query(getattr(payload, "plant_name", ""))
        if plant_name and plant_name.lower() != "unknown":
            return GeneratedQueryResult(
                query=plant_name,
                query_source="plant-name fallback query",
            )

        return GeneratedQueryResult(query="", query_source="empty query")

    def _infer_crop(self, query: str, payload: DiagnosisInput | None) -> str | None:
        if not self.crop_filter_enabled:
            return None

        candidates = []
        if payload and payload.plant_name:
            candidates.append(payload.plant_name)
        if query:
            candidates.append(query)

        for candidate in candidates:
            lowered = str(candidate).lower()
            for alias, canonical in CROP_ALIASES.items():
                if alias.lower() in lowered:
                    return canonical
        return None

    def _vector_search(
        self,
        *,
        query: str,
        top_k: int,
        crop: str | None,
        language: str | None,
        payload: DiagnosisInput | None,
        min_similarity: float,
    ) -> list[dict[str, Any]]:
        if not self.vector_search_enabled:
            raise VectorSearchUnavailable("vector_search_disabled")
        if not PGVECTOR_SQLALCHEMY_AVAILABLE:
            raise VectorSearchUnavailable("pgvector_python_unavailable")
        try:
            has_chunk_table = inspect(engine).has_table(KnowledgeBaseChunk.__tablename__)
        except Exception as exc:
            raise VectorSearchUnavailable(f"table_inspection_failed: {exc}") from exc
        if not has_chunk_table:
            raise VectorSearchUnavailable("knowledge_base_chunks_table_missing")

        session = SessionLocal()
        try:
            # Do not require the requested language to exist before vector search.
            # The KB may be mostly English while the runtime payload language is Chinese.
            # First ensure vector rows exist for the crop (or globally), then try
            # language-aware search with a safe fallback to no language filter.
            if not self._has_vector_rows(session, crop=crop, language=None):
                raise VectorSearchUnavailable("no_vector_rows")

            embedding_client = self.embedding_client
            if embedding_client is None:
                try:
                    embedding_client = create_embedding_client(self.embedding_provider)
                except EmbeddingProviderUnavailable as exc:
                    raise VectorSearchUnavailable(str(exc)) from exc
                self.embedding_client = embedding_client

            try:
                query_embedding = embedding_client.embed_text(query)
            except EmbeddingClientError as exc:
                raise VectorSearchUnavailable(f"embedding_failed: {exc}") from exc

            distance_expression = KnowledgeBaseChunk.embedding.cosine_distance(query_embedding)
            similarity_expression = (1 - distance_expression).label("similarity_score")
            candidate_k = max(top_k * 5, 12)
            coverage_target = max(2, min(top_k, 3))

            print("\n[VECTOR] ===== _vector_search called =====")
            print("[VECTOR] query =", repr(query))
            print("[VECTOR] crop =", repr(crop))
            print("[VECTOR] language =", repr(language))
            print("[VECTOR] min_similarity =", repr(min_similarity))
            print("[VECTOR] top_k =", repr(top_k))
            print("[VECTOR] candidate_k =", repr(candidate_k))
            print("[VECTOR] =================================\n")

            base_query_builder = (
                session.query(KnowledgeBaseChunk, KnowledgeSource, similarity_expression)
                .join(KnowledgeSource, KnowledgeSource.id == KnowledgeBaseChunk.source_id)
                .filter(KnowledgeBaseChunk.embedding.isnot(None))
            )
            if crop:
                base_query_builder = base_query_builder.filter(KnowledgeBaseChunk.crop == crop)

            rows: list[tuple[KnowledgeBaseChunk, KnowledgeSource, float]] = []
            has_matching_language_rows = bool(
                language and self._has_vector_rows(session, crop=crop, language=language)
            )

            if has_matching_language_rows:
                print("[VECTOR] trying with language filter =", repr(language))
                rows.extend(
                    self._query_vector_rows(
                        base_query_builder=base_query_builder,
                        similarity_expression=similarity_expression,
                        language=language,
                        min_similarity=min_similarity,
                        candidate_k=candidate_k,
                    )
                )
                print("[VECTOR] rows with language filter =", len(rows))

            if not rows or len(rows) < coverage_target:
                if language:
                    print("[VECTOR] retrying without language filter")
                rows.extend(
                    self._query_vector_rows(
                        base_query_builder=base_query_builder,
                        similarity_expression=similarity_expression,
                        language=None,
                        min_similarity=min_similarity,
                        candidate_k=candidate_k,
                    )
                )
                rows = self._dedupe_vector_rows(rows)
                print("[VECTOR] rows after language fallback =", len(rows))

            relaxed_threshold = max(0.08, round(min_similarity - 0.05, 4))
            if len(rows) < coverage_target and relaxed_threshold < min_similarity:
                print("[VECTOR] retrying with relaxed threshold =", repr(relaxed_threshold))
                if has_matching_language_rows:
                    rows.extend(
                        self._query_vector_rows(
                            base_query_builder=base_query_builder,
                            similarity_expression=similarity_expression,
                            language=language,
                            min_similarity=relaxed_threshold,
                            candidate_k=candidate_k,
                        )
                    )
                rows.extend(
                    self._query_vector_rows(
                        base_query_builder=base_query_builder,
                        similarity_expression=similarity_expression,
                        language=None,
                        min_similarity=relaxed_threshold,
                        candidate_k=candidate_k,
                    )
                )
                rows = self._dedupe_vector_rows(rows)
                print("[VECTOR] rows after relaxed threshold =", len(rows))

            if not rows:
                print("[VECTOR] no rows matched after vector search")
                return []

            formatted = [
                self._format_vector_result(
                    chunk=chunk,
                    source=source,
                    similarity_score=float(similarity_score or 0.0),
                    query=query,
                    payload=payload,
                )
                for chunk, source, similarity_score in rows
            ]

            ranked = self._rank_results(
                formatted,
                query=query,
                crop=crop,
                payload=payload,
                top_k=top_k,
            )

            print("\n[VECTOR] ===== final ranked results =====")
            print("[VECTOR] ranked_result_count =", len(ranked or []))
            for idx, item in enumerate((ranked or [])[:10], start=1):
                print(
                    f"[VECTOR] result[{idx}] "
                    f"title={item.get('title')!r} "
                    f"score={item.get('similarity_score', item.get('score'))!r} "
                    f"crop={item.get('crop')!r} "
                    f"language={item.get('language')!r}"
                )
            print("[VECTOR] =================================\n")

            return ranked

        except SQLAlchemyError as exc:
            raise VectorSearchUnavailable(f"vector_query_failed: {exc}") from exc
        finally:
            session.close()

    def _keyword_fallback_search(
        self,
        *,
        query: str,
        top_k: int,
        crop: str | None,
        payload: DiagnosisInput | None,
    ) -> list[dict[str, Any]]:
        if not self.keyword_chunk_loader:
            return []

        chunks = self.keyword_chunk_loader()
        if not chunks:
            return []

        query_tokens = _tokenize(query)
        scored_results: list[dict[str, Any]] = []
        for chunk in chunks:
            chunk_crop = str(chunk.get("crop") or "").strip().lower()
            if crop and chunk_crop and chunk_crop != crop:
                continue
            if crop and not chunk_crop:
                candidate_text = " ".join(
                    str(chunk.get(field) or "")
                    for field in ("title", "source", "snippet", "disease")
                ).lower()
                if crop not in candidate_text:
                    continue

            score = _score_tokens(query_tokens, set(chunk.get("tokens") or []))
            if score <= 0:
                continue
            scored_results.append(
                self._format_keyword_result(
                    chunk=chunk,
                    lexical_score=float(score),
                    query=query,
                    payload=payload,
                )
            )

        return self._rank_results(
            scored_results,
            query=query,
            crop=crop,
            payload=payload,
            top_k=top_k,
        )

    def _format_vector_result(
        self,
        *,
        chunk: KnowledgeBaseChunk,
        source: KnowledgeSource,
        similarity_score: float,
        query: str,
        payload: DiagnosisInput | None,
    ) -> dict[str, Any]:
        metadata = chunk.metadata_json if isinstance(chunk.metadata_json, dict) else {}
        source_metadata = source.metadata_json if isinstance(source.metadata_json, dict) else {}
        snippet_source = _normalize_text(metadata.get("supporting_passage")) or chunk.chunk_text
        symptoms = _merge_unique_lists(
            metadata.get("symptoms"),
            source_metadata.get("symptoms"),
            _extract_symptom_phrases(snippet_source),
        )
        favorable_conditions = _merge_unique_lists(
            metadata.get("favorable_conditions"),
            source_metadata.get("favorable_conditions"),
            _extract_condition_candidates_from_text(snippet_source),
        )
        management = _merge_unique_lists(
            metadata.get("management"),
            source_metadata.get("management"),
            _extract_management_candidates_from_text(snippet_source),
        )
        causes_pathogen = _normalize_text(
            metadata.get("causes_pathogen") or source_metadata.get("causes_pathogen")
        )
        disease = _normalize_disease_name(
            chunk.disease or metadata.get("disease") or source_metadata.get("disease"),
            fallback_title=chunk.title,
        )
        source_family = _normalize_text(
            metadata.get("source_family") or source_metadata.get("source_family") or "sample_demo"
        ).lower()
        source_name = source.source_name or metadata.get("source_name") or source.source_url or f"source:{source.id}"
        matched_symptoms = _match_symptoms(
            query=query,
            payload_notes=getattr(payload, "notes", ""),
            symptoms=symptoms,
            fallback_text=snippet_source,
        )
        management_summary = _normalize_text(
            metadata.get("management_summary") or source_metadata.get("management_summary")
        ) or _build_management_summary(management, snippet_source)
        evidence_summary = _normalize_text(
            metadata.get("evidence_summary") or source_metadata.get("evidence_summary")
        ) or _build_evidence_summary(
            disease=disease,
            symptoms=symptoms,
            causes_pathogen=causes_pathogen,
            favorable_conditions=favorable_conditions,
            matched_symptoms=matched_symptoms,
        )
        diagnostic_evidence = _build_diagnostic_evidence(
            disease=disease,
            key_symptoms=matched_symptoms or symptoms[:3],
            favorable_conditions=favorable_conditions,
            management_summary=management_summary,
            source=source_name,
            source_url=source.source_url or "",
            similarity_score=similarity_score,
            evidence_summary=evidence_summary,
        )
        result = {
            "title": chunk.title,
            "source": source_name,
            "snippet": _build_snippet(snippet_source),
            "url": source.source_url or "",
            "source_url": source.source_url or "",
            "source_type": "knowledge_base",
            "similarity_score": round(similarity_score, 4),
            "score": round(similarity_score, 4),
            "crop": _normalize_text(
                chunk.crop
                or metadata.get("crop")
                or source_metadata.get("crop")
                or self._infer_crop(f"{chunk.title}\n{snippet_source}")
            ).lower(),
            "disease": disease,
            "reference_symptoms": symptoms[:4],
            "causes_pathogen": causes_pathogen,
            "favorable_conditions": favorable_conditions,
            "matched_symptoms": matched_symptoms,
            "management_summary": management_summary,
            "evidence_summary": evidence_summary,
            "diagnostic_evidence": diagnostic_evidence,
            "evidence_card": _build_evidence_card(diagnostic_evidence),
            "knowledge_summary": _build_knowledge_summary(
                title=chunk.title,
                source=source_name,
                disease=disease,
                matched_symptoms=matched_symptoms,
                symptoms=symptoms,
                favorable_conditions=favorable_conditions,
                management_summary=management_summary,
                similarity_score=similarity_score,
            ),
            "language": chunk.language or source.language or _normalize_text(metadata.get("language")),
            "source_family": source_family,
            "record_format": _normalize_text(
                metadata.get("record_format") or source_metadata.get("record_format")
            ),
            "_base_similarity": float(similarity_score),
            "_source_family": source_family,
        }
        return result

    def _format_keyword_result(
        self,
        *,
        chunk: dict[str, Any],
        lexical_score: float,
        query: str,
        payload: DiagnosisInput | None,
    ) -> dict[str, Any]:
        snippet_text = str(chunk.get("snippet") or "")
        symptoms = _merge_unique_lists(
            chunk.get("symptoms"),
            _extract_symptom_phrases(snippet_text),
        )
        favorable_conditions = _merge_unique_lists(
            chunk.get("favorable_conditions"),
            _extract_condition_candidates_from_text(snippet_text),
        )
        management = _merge_unique_lists(
            chunk.get("management"),
            _extract_management_candidates_from_text(snippet_text),
        )
        causes_pathogen = _normalize_text(chunk.get("causes_pathogen"))
        disease = _normalize_disease_name(
            chunk.get("disease"),
            fallback_title=str(chunk.get("title", "")),
        )
        matched_symptoms = _match_symptoms(
            query=query,
            payload_notes=getattr(payload, "notes", ""),
            symptoms=symptoms,
            fallback_text=snippet_text,
        )
        management_summary = _normalize_text(
            chunk.get("management_summary")
        ) or _build_management_summary(management, snippet_text)
        evidence_summary = _normalize_text(
            chunk.get("evidence_summary")
        ) or _build_evidence_summary(
            disease=disease,
            symptoms=symptoms,
            causes_pathogen=causes_pathogen,
            favorable_conditions=favorable_conditions,
            matched_symptoms=matched_symptoms,
        )
        diagnostic_evidence = _build_diagnostic_evidence(
            disease=disease,
            key_symptoms=matched_symptoms or symptoms[:3],
            favorable_conditions=favorable_conditions,
            management_summary=management_summary,
            source=str(chunk.get("source", "")),
            source_url=str(chunk.get("source_url") or chunk.get("url") or ""),
            similarity_score=float(lexical_score),
            evidence_summary=evidence_summary,
        )
        return {
            "title": chunk.get("title", "Untitled source"),
            "source": chunk.get("source", ""),
            "snippet": _build_snippet(snippet_text),
            "url": chunk.get("url", ""),
            "source_url": chunk.get("source_url") or chunk.get("url", ""),
            "source_type": chunk.get("source_type", "knowledge_base"),
            "similarity_score": round(float(lexical_score), 4),
            "score": round(float(lexical_score), 4),
            "crop": _normalize_text(chunk.get("crop", "")).lower(),
            "disease": disease,
            "reference_symptoms": symptoms[:4],
            "causes_pathogen": causes_pathogen,
            "favorable_conditions": favorable_conditions,
            "matched_symptoms": matched_symptoms,
            "management_summary": management_summary,
            "evidence_summary": evidence_summary,
            "diagnostic_evidence": diagnostic_evidence,
            "evidence_card": _build_evidence_card(diagnostic_evidence),
            "knowledge_summary": _build_knowledge_summary(
                title=chunk.get("title", "Untitled source"),
                source=str(chunk.get("source", "")),
                disease=disease,
                matched_symptoms=matched_symptoms,
                symptoms=symptoms,
                favorable_conditions=favorable_conditions,
                management_summary=management_summary,
                similarity_score=float(lexical_score),
            ),
            "language": _normalize_text(chunk.get("language")),
            "source_family": _normalize_text(chunk.get("source_family") or "legacy_docs").lower(),
            "_base_similarity": float(lexical_score),
            "_source_family": _normalize_text(chunk.get("source_family") or "legacy_docs").lower(),
        }

    def _rank_results(
        self,
        results: list[dict[str, Any]],
        *,
        query: str,
        crop: str | None,
        payload: DiagnosisInput | None,
        top_k: int,
    ) -> list[dict[str, Any]]:
        if not results:
            return []

        query_text = " ".join(
            item for item in [query, getattr(payload, "notes", ""), getattr(payload, "plant_name", "")]
            if item
        )
        query_tokens = _tokenize(query_text)

        remaining = []
        for item in results:
            item["_rank_score"] = self._static_rank(item, query_tokens=query_tokens, crop=crop)
            remaining.append(item)

        selected: list[dict[str, Any]] = []
        target_count = max(1, min(top_k, len(remaining)))
        while remaining and len(selected) < target_count:
            best_item = max(
                remaining,
                key=lambda item: item["_rank_score"] + _diversity_bonus(item, selected),
            )
            selected.append(best_item)
            remaining.remove(best_item)

        return [_strip_internal_fields(item) for item in selected]

    def _static_rank(
        self,
        item: dict[str, Any],
        *,
        query_tokens: set[str],
        crop: str | None,
    ) -> float:
        title_tokens = _tokenize(
            " ".join(
                str(part or "")
                for part in (
                    item.get("title"),
                    item.get("disease"),
                    " ".join(item.get("matched_symptoms") or []),
                )
            )
        )
        matched_symptoms = item.get("matched_symptoms") or []
        favorable_conditions = item.get("favorable_conditions") or []
        score = float(item.get("_base_similarity") or 0.0)
        if crop and item.get("crop") == crop:
            score += 0.07
        score += min(0.16, 0.035 * len(matched_symptoms))
        score += min(0.06, 0.02 * len(favorable_conditions))
        if item.get("management_summary"):
            score += 0.03
        if item.get("evidence_summary"):
            score += 0.03
        if item.get("source_url"):
            score += 0.02
        score += min(0.1, 0.02 * _score_tokens(query_tokens, title_tokens))
        score += _source_quality_bonus(str(item.get("_source_family") or ""))
        score += _grape_hint_bonus(query_tokens, item)
        return score

    def _query_vector_rows(
        self,
        *,
        base_query_builder,
        similarity_expression,
        language: str | None,
        min_similarity: float,
        candidate_k: int,
    ) -> list[tuple[KnowledgeBaseChunk, KnowledgeSource, float]]:
        query_builder = base_query_builder
        if language:
            query_builder = query_builder.filter(KnowledgeBaseChunk.language == language)
        return (
            query_builder
            .filter(similarity_expression >= min_similarity)
            .order_by(desc(similarity_expression))
            .limit(candidate_k)
            .all()
        )

    def _dedupe_vector_rows(
        self,
        rows: list[tuple[KnowledgeBaseChunk, KnowledgeSource, float]],
    ) -> list[tuple[KnowledgeBaseChunk, KnowledgeSource, float]]:
        best_rows: dict[tuple[Any, ...], tuple[KnowledgeBaseChunk, KnowledgeSource, float]] = {}
        for chunk, source, similarity_score in rows:
            key = (
                getattr(chunk, "id", None),
                getattr(source, "id", None),
                getattr(chunk, "chunk_index", None),
                chunk.title,
            )
            existing = best_rows.get(key)
            if existing is None or float(similarity_score or 0.0) > float(existing[2] or 0.0):
                best_rows[key] = (chunk, source, similarity_score)
        return list(best_rows.values())

    def _has_vector_rows(
        self,
        session,
        *,
        crop: str | None,
        language: str | None,
    ) -> bool:
        try:
            has_chunk_table = inspect(engine).has_table(KnowledgeBaseChunk.__tablename__)
        except Exception:
            return False
        if not has_chunk_table:
            return False

        query_builder = session.query(KnowledgeBaseChunk.id).filter(
            KnowledgeBaseChunk.embedding.isnot(None)
        )
        if crop:
            query_builder = query_builder.filter(KnowledgeBaseChunk.crop == crop)
        if language:
            query_builder = query_builder.filter(KnowledgeBaseChunk.language == language)
            if query_builder.first() is None:
                query_builder = session.query(KnowledgeBaseChunk.id).filter(
                    KnowledgeBaseChunk.embedding.isnot(None)
                )
                if crop:
                    query_builder = query_builder.filter(KnowledgeBaseChunk.crop == crop)
                return query_builder.first() is not None
        return query_builder.first() is not None


def _normalize_language(language: str | None) -> str:
    normalized = (language or "").strip().lower()
    if normalized.startswith("zh"):
        return "zh"
    if normalized.startswith("en"):
        return "en"
    if normalized.startswith("fr"):
        return "fr"
    if normalized.startswith("de"):
        return "de"
    return normalized or "zh"


def _normalize_query(query: str | None) -> str:
    return " ".join((query or "").strip().split())


def _query_is_weak(query: str) -> bool:
    tokens = re.findall(r"[a-zA-Z\u4e00-\u9fff][a-zA-Z0-9_\-\u4e00-\u9fff]+", query)
    return len(tokens) < 2 or len(query) < 8


def _compose_contextual_query(query: str, payload: DiagnosisInput) -> str:
    parts = []
    plant_name = _normalize_query(payload.plant_name)
    if plant_name and plant_name.lower() != "unknown":
        parts.append(plant_name)
    if query:
        parts.append(query)
    notes = _shorten_query_text(payload.notes, max_tokens=22)
    if notes:
        parts.append(notes)
    merged = " ".join(part for part in parts if part)
    tokens = []
    seen: set[str] = set()
    for token in re.split(r"\s+", merged):
        normalized = token.strip()
        lowered = normalized.lower()
        if normalized and lowered not in seen:
            tokens.append(normalized)
            seen.add(lowered)
    return " ".join(tokens[:22]).strip()


def _shorten_query_text(text: str, *, max_tokens: int = 18) -> str:
    tokens = [token for token in re.split(r"\s+", (text or "").strip()) if token]
    return " ".join(tokens[:max_tokens]).strip()


def _build_snippet(text: str, *, max_chars: int = 420) -> str:
    normalized = " ".join((text or "").split())
    return normalized[:max_chars]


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


def _merge_unique_lists(*values: Any) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for value in values:
        for item in _clean_list(value):
            lowered = item.lower()
            if lowered not in seen:
                merged.append(item)
                seen.add(lowered)
    return merged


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


def _normalize_disease_name(value: Any, *, fallback_title: str = "") -> str:
    raw = _normalize_text(value) or _normalize_text(fallback_title)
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


def _match_symptoms(
    *,
    query: str,
    payload_notes: str,
    symptoms: list[str],
    fallback_text: str,
) -> list[str]:
    symptom_candidates = _clean_list(symptoms)
    if not symptom_candidates and fallback_text:
        symptom_candidates = _extract_symptom_phrases(fallback_text)
    haystack = " ".join((query or "", payload_notes or "")).lower()
    if not haystack:
        return symptom_candidates[:3]

    matched = []
    haystack_tokens = _tokenize(haystack)
    for symptom in symptom_candidates:
        symptom_text = symptom.lower()
        symptom_tokens = _tokenize(symptom_text)
        if symptom_text in haystack or _score_tokens(haystack_tokens, symptom_tokens) > 0:
            matched.append(symptom)
    return matched[:4]


def _extract_symptom_phrases(text: str) -> list[str]:
    matches = re.findall(r"Symptoms:\s*(.+?)(?:\n|$)", text or "", flags=re.IGNORECASE)
    if matches:
        return _clean_list(matches[0])
    snippets = re.findall(r"(?:brown|yellow|dark|necrotic)[^.;]{0,60}", text or "", flags=re.IGNORECASE)
    return _clean_list(snippets[:4])


def _build_evidence_summary(
    *,
    disease: str,
    symptoms: list[str],
    causes_pathogen: str,
    favorable_conditions: list[str],
    matched_symptoms: list[str],
) -> str:
    parts = []
    if disease:
        parts.append(f"Likely reference disease: {disease}.")
    if matched_symptoms:
        parts.append("Matched symptoms: " + "; ".join(matched_symptoms) + ".")
    elif symptoms:
        parts.append("Typical symptoms: " + "; ".join(symptoms[:3]) + ".")
    if causes_pathogen:
        parts.append(f"Pathogen or cause: {causes_pathogen}.")
    if favorable_conditions:
        parts.append("High-risk conditions: " + "; ".join(favorable_conditions[:3]) + ".")
    return " ".join(parts).strip()


def _build_diagnostic_evidence(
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
        "key_symptoms": key_symptoms[:4],
        "conditions": favorable_conditions[:3],
        "management": management_summary,
        "source": source,
        "source_url": source_url,
        "similarity": round(float(similarity_score or 0.0), 4),
        "evidence_summary": evidence_summary,
    }


def _build_management_summary(management: list[str], fallback_text: str) -> str:
    items = _clean_list(management)
    if not items:
        items = _extract_management_candidates_from_text(fallback_text)
    return "; ".join(items[:3])


def _build_evidence_card(evidence: dict[str, Any]) -> str:
    if not isinstance(evidence, dict):
        return ""

    lines = []
    disease = _normalize_text(evidence.get("disease"))
    symptoms = _clean_list(evidence.get("key_symptoms"))
    conditions = _clean_list(evidence.get("conditions"))
    management = _normalize_text(evidence.get("management"))
    source = _normalize_text(evidence.get("source"))
    source_url = _normalize_text(evidence.get("source_url"))
    similarity = evidence.get("similarity")
    evidence_summary = _normalize_text(evidence.get("evidence_summary"))

    if disease:
        lines.append(f"Disease: {disease}")
    if symptoms:
        lines.append("Key symptoms: " + "; ".join(symptoms[:3]))
    if conditions:
        lines.append("Conditions: " + "; ".join(conditions[:3]))
    if management:
        lines.append(f"Management: {management}")
    if source:
        lines.append(f"Source: {source}")
    if source_url:
        lines.append(f"Source URL: {source_url}")
    if similarity not in (None, ""):
        lines.append(f"Similarity: {similarity}")
    if evidence_summary:
        lines.append(f"Evidence summary: {evidence_summary}")
    return "\n".join(lines)


def _build_knowledge_summary(
    *,
    title: str,
    source: str,
    disease: str,
    matched_symptoms: list[str],
    symptoms: list[str],
    favorable_conditions: list[str],
    management_summary: str,
    similarity_score: float,
) -> str:
    symptom_bits = matched_symptoms or symptoms[:3]
    parts = [
        f"{title} from {source}",
        f"disease={disease or 'unknown'}",
    ]
    if symptom_bits:
        parts.append("symptoms=" + "; ".join(symptom_bits[:3]))
    if favorable_conditions:
        parts.append("risk=" + "; ".join(favorable_conditions[:2]))
    if management_summary:
        parts.append("management=" + management_summary)
    parts.append(f"similarity={round(float(similarity_score), 4)}")
    return " | ".join(part for part in parts if part)


def _extract_condition_candidates_from_text(text: str) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", text or "")
    keywords = {
        "humid",
        "humidity",
        "wet",
        "rain",
        "rainfall",
        "leaf wetness",
        "moisture",
        "warm",
        "cool",
        "dry",
        "dew",
        "temperature",
    }
    items = []
    for sentence in sentences:
        normalized = " ".join(sentence.strip().split())
        if normalized and any(keyword in normalized.lower() for keyword in keywords):
            items.append(normalized.rstrip("."))
    return _clean_list(items[:5])


def _extract_management_candidates_from_text(text: str) -> list[str]:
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
    return _clean_list(items[:5])


def _source_quality_bonus(source_family: str) -> float:
    normalized = (source_family or "").lower()
    if normalized == "plantwiseplus":
        return 0.08
    if normalized in {"eppo", "eppo_mapping"}:
        return 0.05
    if normalized == "sample_demo":
        return 0.02
    return 0.0


def _grape_hint_bonus(query_tokens: set[str], item: dict[str, Any]) -> float:
    if item.get("crop") != "grape":
        return 0.0
    disease_text = " ".join(
        str(part or "")
        for part in (item.get("disease"), item.get("title"), item.get("snippet"))
    ).lower()
    best_bonus = 0.0
    for disease_name, hint_tokens in GRAPE_DISEASE_HINTS.items():
        bonus = 0.0
        if disease_name in disease_text:
            bonus += 0.03
        overlap = len(query_tokens & hint_tokens)
        bonus += min(0.04, 0.01 * overlap)
        if bonus > best_bonus:
            best_bonus = bonus
    return best_bonus


def _diversity_bonus(item: dict[str, Any], selected: list[dict[str, Any]]) -> float:
    disease = str(item.get("disease") or item.get("title") or "").strip().lower()
    title = str(item.get("title") or "").strip().lower()
    source = str(item.get("source") or "").strip().lower()
    selected_keys = {
        (
            str(choice.get("title") or "").strip().lower(),
            str(choice.get("source") or "").strip().lower(),
        )
        for choice in selected
    }
    if (title, source) in selected_keys:
        return -0.12

    selected_diseases = {
        str(choice.get("disease") or choice.get("title") or "").strip().lower()
        for choice in selected
    }
    selected_sources = {
        str(choice.get("source") or "").strip().lower()
        for choice in selected
    }
    if disease and disease in selected_diseases:
        if source and source not in selected_sources:
            return 0.01
        return -0.02
    if source and source not in selected_sources:
        return 0.03
    return 0.02


def _strip_internal_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in item.items()
        if not key.startswith("_")
    }
