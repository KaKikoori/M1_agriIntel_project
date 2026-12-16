"""Import open agriculture JSON data into the semantic knowledge-base tables."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import inspect

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core.knowledge_base.indexer import (  # noqa: E402
    chunk_record,
    load_open_agri_records,
    normalize_open_agri_record,
    upsert_knowledge_chunks,
    upsert_knowledge_source,
)
from database.connection import SessionLocal, engine, init_database  # noqa: E402


def run_import(
    path: str | None = None,
    *,
    source_family: str | None = None,
    input_format: str | None = None,
) -> dict[str, int]:
    init_database()
    if not inspect(engine).has_table("knowledge_base_chunks"):
        raise RuntimeError(
            "knowledge_base_chunks table is unavailable. Ensure pgvector extension is installed and run database initialization first."
        )

    records = load_open_agri_records(path, source_family=source_family, input_format=input_format)
    stats = {"records": 0, "sources": 0, "chunks": 0, "skipped": 0}
    seen_source_ids: set[int] = set()

    session = SessionLocal()
    try:
        for raw_record in records:
            normalized_record = normalize_open_agri_record(raw_record)
            if not normalized_record.content:
                stats["skipped"] += 1
                continue

            source = upsert_knowledge_source(session, normalized_record)
            if source.id not in seen_source_ids:
                stats["sources"] += 1
                seen_source_ids.add(source.id)
            chunks = chunk_record(normalized_record)
            stats["chunks"] += upsert_knowledge_chunks(
                session,
                source,
                chunks,
                embedding_client=None,
            )
            stats["records"] += 1

        session.commit()
        return stats
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Import open agriculture JSON data.")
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
    args = parser.parse_args()

    stats = run_import(
        args.path,
        source_family=args.source_family,
        input_format=args.input_format,
    )
    print(
        "Imported open agriculture data:",
        f"records={stats['records']}",
        f"sources={stats['sources']}",
        f"chunks={stats['chunks']}",
        f"skipped={stats['skipped']}",
    )


if __name__ == "__main__":
    main()
