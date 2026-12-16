import os

from dotenv import load_dotenv
from sqlalchemy import inspect
from sqlalchemy import create_engine, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

load_dotenv()

# Database connection configuration
DEFAULT_DATABASE_URL = "postgresql://postgres:996187@localhost:5432/agriintel"
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)

# Create engine
engine = create_engine(SQLALCHEMY_DATABASE_URL)

# Create local session class
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Create base class for models
Base = declarative_base()


def get_db():
    """Database session dependency for FastAPI routes."""

    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_database() -> None:
    """Create missing tables and apply additive schema upgrades.

    The repository does not yet use Alembic, so we keep the migration strategy
    intentionally small and additive. The SQL migration file is provided for
    manual use, and the startup hook mirrors those `ADD COLUMN IF NOT EXISTS`
    upgrades to reduce disruption for local development.
    """

    from database import models

    vector_extension_ready = False
    with engine.begin() as connection:
        try:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        except Exception as exc:
            print(f"⚠️ pgvector extension warning: {exc}")

        try:
            vector_extension_ready = bool(
                connection.execute(
                    text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
                ).scalar()
            )
        except Exception as exc:
            print(f"⚠️ pgvector availability check warning: {exc}")
            vector_extension_ready = False

    Base.metadata.create_all(
        bind=engine,
        tables=[
            models.User.__table__,
            models.Plant.__table__,
            models.Diagnosis.__table__,
            models.KnowledgeSource.__table__,
        ],
    )
    if vector_extension_ready:
        try:
            Base.metadata.create_all(
                bind=engine,
                tables=[models.KnowledgeBaseChunk.__table__],
            )
        except Exception as exc:
            print(f"⚠️ Knowledge base chunk table initialization warning: {exc}")

    statements = [
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS mode_used VARCHAR(32)",
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS uncertainty_notes TEXT",
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS source_grounding_summary TEXT",
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS tool_trace_summary TEXT",
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS external_sources_used JSON",
        "ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS agent_trace JSON",
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        if vector_extension_ready and inspect(engine).has_table("knowledge_base_chunks"):
            kb_statements = [
                "CREATE INDEX IF NOT EXISTS ix_knowledge_sources_source_url ON knowledge_sources (source_url)",
                "CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_source_id ON knowledge_base_chunks (source_id)",
                "CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_crop ON knowledge_base_chunks (crop)",
                "CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_language ON knowledge_base_chunks (language)",
                "CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_updated_at ON knowledge_base_chunks (updated_at)",
            ]
            for statement in kb_statements:
                connection.execute(text(statement))
