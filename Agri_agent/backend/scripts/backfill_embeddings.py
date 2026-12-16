"""Backfill missing embeddings for indexed agriculture knowledge chunks."""

from __future__ import annotations

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import joinedload

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core.embeddings import create_embedding_client  # noqa: E402
from database.connection import SessionLocal, engine, init_database  # noqa: E402
from database.models import KnowledgeBaseChunk, KnowledgeSource  # noqa: E402


def run_backfill(
    *,
    batch_size: int = 16,
    crop: str | None = None,
    source_family: str | None = None,
) -> dict[str, int]:
    init_database()
    if not inspect(engine).has_table("knowledge_base_chunks"):
        raise RuntimeError(
            "knowledge_base_chunks table is unavailable. Ensure pgvector extension is installed and run database initialization first."
        )

    embedding_client = create_embedding_client()
    stats = {"updated": 0, "skipped": 0, "failed": 0}

    session = SessionLocal()
    try:
        query_builder = session.query(KnowledgeBaseChunk).options(
            joinedload(KnowledgeBaseChunk.source)
        ).filter(
            KnowledgeBaseChunk.embedding.is_(None)
        )
        if crop:
            query_builder = query_builder.filter(
                KnowledgeBaseChunk.crop == crop.strip().lower()
            )

        pending_chunks = query_builder.order_by(KnowledgeBaseChunk.id.asc()).all()
        if source_family:
            normalized_source_family = source_family.strip().lower()
            pending_chunks = [
                chunk
                for chunk in pending_chunks
                if _chunk_source_family(chunk) == normalized_source_family
            ]

        for offset in range(0, len(pending_chunks), max(1, batch_size)):
            batch = pending_chunks[offset : offset + max(1, batch_size)]
            eligible_chunks = [chunk for chunk in batch if chunk.chunk_text and chunk.chunk_text.strip()]
            texts = [chunk.chunk_text for chunk in eligible_chunks]

            if not texts:
                stats["skipped"] += len(batch)
                continue

            try:
                embeddings = embedding_client.embed_texts(texts)
            except Exception as e:
                preview = texts[0][:120] if texts else ""
                print(
                    f"[ERROR] embed_texts failed for batch size={len(batch)} "
                    f"preview={preview!r}: {e}"
                )
                traceback.print_exc()
                stats["failed"] += len(batch)
                continue

            for chunk, embedding in zip(eligible_chunks, embeddings):
                chunk.embedding = embedding
                chunk.updated_at = datetime.utcnow()
                stats["updated"] += 1

            stats["skipped"] += len(batch) - len(eligible_chunks)
            session.commit()

        return stats

    except Exception as e:
        session.rollback()
        print(f"[ERROR] backfill_embeddings failed: {e}")
        traceback.print_exc()
        raise

    finally:
        session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill knowledge-base embeddings.")
    parser.add_argument("--batch-size", type=int, default=16, help="Embedding batch size.")
    parser.add_argument("--crop", default=None, help="Only backfill rows for a specific crop.")
    parser.add_argument(
        "--source-family",
        default=None,
        help="Only backfill rows for a specific source family, e.g. plantwiseplus.",
    )
    args = parser.parse_args()

    stats = run_backfill(
        batch_size=args.batch_size,
        crop=args.crop,
        source_family=args.source_family,
    )
    print(
        "Backfill complete:",
        f"updated={stats['updated']}",
        f"skipped={stats['skipped']}",
        f"failed={stats['failed']}",
    )


if __name__ == "__main__":
    main()


def _chunk_source_family(chunk: KnowledgeBaseChunk) -> str:
    metadata = chunk.metadata_json if isinstance(chunk.metadata_json, dict) else {}
    if metadata.get("source_family"):
        return str(metadata.get("source_family")).strip().lower()
    source = getattr(chunk, "source", None)
    if isinstance(source, KnowledgeSource):
        source_metadata = source.metadata_json if isinstance(source.metadata_json, dict) else {}
        if source_metadata.get("source_family"):
            return str(source_metadata.get("source_family")).strip().lower()
    return ""
