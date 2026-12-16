"""Embedding clients for semantic knowledge-base retrieval."""

from core.embeddings.base import (
    EmbeddingClient,
    EmbeddingClientError,
    EmbeddingProviderUnavailable,
)
from core.embeddings.gemini_embeddings import GeminiEmbeddingClient


def create_embedding_client(provider: str | None = None) -> EmbeddingClient:
    normalized = (provider or "gemini").strip().lower()
    if normalized == "gemini":
        return GeminiEmbeddingClient()
    raise EmbeddingProviderUnavailable(
        f"Embedding provider '{normalized}' is not implemented."
    )


__all__ = [
    "EmbeddingClient",
    "EmbeddingClientError",
    "EmbeddingProviderUnavailable",
    "GeminiEmbeddingClient",
    "create_embedding_client",
]
