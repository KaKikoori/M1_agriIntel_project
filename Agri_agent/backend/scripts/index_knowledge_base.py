"""One-shot knowledge-base indexing entrypoint."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import text

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from database.connection import engine, init_database  # noqa: E402
from scripts.backfill_embeddings import run_backfill  # noqa: E402
from scripts.import_open_agri_data import run_import  # noqa: E402


def ensure_vector_index(*, recreate: bool = False, lists: int = 100) -> None:
    with engine.begin() as connection:
        if recreate:
            connection.execute(
                text("DROP INDEX IF EXISTS idx_knowledge_base_chunks_embedding_ivfflat")
            )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_base_chunks_embedding_ivfflat "
                "ON knowledge_base_chunks USING ivfflat (embedding vector_cosine_ops) "
                f"WITH (lists = {int(lists)})"
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Index the semantic agriculture knowledge base.")
    parser.add_argument(
        "--path",
        default=None,
        help="Path to the open agriculture JSON file. Defaults to OPEN_AGRI_DATA_PATH.",
    )
    parser.add_argument(
        "--source-family",
        default=None,
        help="Knowledge source family, e.g. sample_demo, plantwiseplus, or eppo.",
    )
    parser.add_argument(
        "--input-format",
        default=None,
        help="Input format override, e.g. json, csv, html, or txt.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=16,
        help="Batch size used when generating embeddings.",
    )
    parser.add_argument(
        "--recreate-index",
        action="store_true",
        help="Drop and recreate the ivfflat vector index after backfilling embeddings.",
    )
    args = parser.parse_args()

    init_database()
    import_stats = run_import(
        args.path,
        source_family=args.source_family,
        input_format=args.input_format,
    )
    backfill_stats = run_backfill(
        batch_size=args.batch_size,
        source_family=args.source_family,
    )
    ensure_vector_index(recreate=args.recreate_index)

    print(
        "Knowledge-base indexing complete:",
        f"records={import_stats['records']}",
        f"chunks={import_stats['chunks']}",
        f"embeddings_updated={backfill_stats['updated']}",
        f"embeddings_failed={backfill_stats['failed']}",
    )


if __name__ == "__main__":
    main()
