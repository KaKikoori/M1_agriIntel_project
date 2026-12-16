"""Provider-neutral embedding interfaces for semantic retrieval."""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingClientError(RuntimeError):
    """Base exception for embedding failures."""


class EmbeddingProviderUnavailable(EmbeddingClientError):
    """Raised when an embedding provider is not configured or unavailable."""


def normalize_text_for_embedding(text: str) -> str:
    """Normalize text before sending it to an embedding model."""

    normalized = " ".join((text or "").strip().split())
    return normalized[:8000]


class EmbeddingClient(ABC):
    """Abstract embedding client used by the knowledge-base retriever."""

    @abstractmethod
    def embed_text(self, text: str) -> list[float]:
        raise NotImplementedError

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError
