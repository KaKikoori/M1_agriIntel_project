"""Gemini embedding client for vector knowledge-base retrieval."""

from __future__ import annotations

import os

from google import genai
from google.genai import types

from core.embeddings.base import (
    EmbeddingClient,
    EmbeddingClientError,
    EmbeddingProviderUnavailable,
    normalize_text_for_embedding,
)


class GeminiEmbeddingClient(EmbeddingClient):
    """Embedding client backed by Gemini embedding models."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str | None = None,
        output_dimensionality: int | None = None,
        task_type: str | None = None,
    ) -> None:
        resolved_api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not resolved_api_key:
            raise EmbeddingProviderUnavailable(
                "GEMINI_API_KEY is required for Gemini embeddings."
            )

        self.client = genai.Client(api_key=resolved_api_key)
        self.model_name = model_name or os.getenv(
            "EMBEDDING_MODEL", "gemini-embedding-001"
        )
        self.output_dimensionality = int(
            output_dimensionality or os.getenv("KB_VECTOR_DIM", "768")
        )
        self.task_type = (task_type or os.getenv("EMBEDDING_TASK_TYPE", "SEMANTIC_SIMILARITY")).strip()

    def embed_text(self, text: str) -> list[float]:
        embeddings = self.embed_texts([text])
        if not embeddings:
            raise EmbeddingClientError("Gemini embedding response was empty.")
        return embeddings[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        normalized_texts = []
        for text in texts:
            normalized = normalize_text_for_embedding(text)
            if normalized:
                normalized_texts.append(normalized)
        if not normalized_texts:
            raise EmbeddingClientError("Embedding requires at least one non-empty text.")

        try:
            response = self.client.models.embed_content(
                model=self.model_name,
                contents=normalized_texts,
                config=types.EmbedContentConfig(
                    taskType=self.task_type,
                    outputDimensionality=self.output_dimensionality,
                ),
            )
        except Exception as exc:
            raise EmbeddingClientError(f"Gemini embedding request failed: {exc}") from exc

        raw_embeddings = getattr(response, "embeddings", None) or []
        vectors: list[list[float]] = []
        for item in raw_embeddings:
            values = getattr(item, "values", None) or []
            if not values:
                raise EmbeddingClientError("Gemini embedding response contained an empty vector.")
            vectors.append(self._normalize_dimension(values))

        if len(vectors) != len(normalized_texts):
            raise EmbeddingClientError(
                "Gemini embedding response count did not match the requested text count."
            )
        return vectors

    def _normalize_dimension(self, values: list[float]) -> list[float]:
        numeric_values = [float(item) for item in values]
        if len(numeric_values) == self.output_dimensionality:
            return numeric_values
        if len(numeric_values) > self.output_dimensionality:
            return numeric_values[: self.output_dimensionality]
        return numeric_values + [0.0] * (self.output_dimensionality - len(numeric_values))
