import os
from datetime import datetime

from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Numeric, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import UserDefinedType
from .connection import Base

try:
    from pgvector.sqlalchemy import Vector as PgVector

    PGVECTOR_SQLALCHEMY_AVAILABLE = True
except Exception:
    PGVECTOR_SQLALCHEMY_AVAILABLE = False

    class PgVector(UserDefinedType):
        """Fallback SQLAlchemy vector type when pgvector-python is unavailable.

        This still renders a PostgreSQL `VECTOR(dim)` column so the database can
        store embeddings when the pgvector extension is available, while keeping
        the rest of the application importable in environments that do not have
        the Python pgvector package installed yet.
        """

        cache_ok = True

        def __init__(self, dimensions: int) -> None:
            self.dimensions = int(dimensions)

        def get_col_spec(self, **kwargs) -> str:
            return f"VECTOR({self.dimensions})"

        def bind_processor(self, dialect):
            def process(value):
                if value is None:
                    return None
                if isinstance(value, str):
                    return value
                if isinstance(value, (list, tuple)):
                    return "[" + ",".join(_format_vector_value(item) for item in value) + "]"
                return value

            return process

        def result_processor(self, dialect, coltype):
            def process(value):
                if value is None or isinstance(value, list):
                    return value
                if isinstance(value, memoryview):
                    value = value.tobytes().decode("utf-8")
                text = str(value).strip()
                if not text:
                    return []
                if text.startswith("[") and text.endswith("]"):
                    text = text[1:-1]
                if not text:
                    return []
                return [float(item.strip()) for item in text.split(",") if item.strip()]

            return process


KB_VECTOR_DIM = max(1, int(os.getenv("KB_VECTOR_DIM", "768")))


def _format_vector_value(value: object) -> str:
    number = float(value)
    formatted = f"{number:.12f}"
    return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    preferred_lang = Column(String, default="zh")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    plants = relationship("Plant", back_populates="owner")
    diagnoses = relationship("Diagnosis", back_populates="user")


class Plant(Base):
    __tablename__ = "plants"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"))
    nickname = Column(String, nullable=False)
    species = Column(String)
    planted_date = Column(DateTime)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    owner = relationship("User", back_populates="plants")
    diagnoses = relationship("Diagnosis", back_populates="plant")


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"))
    plant_id = Column(Integer, ForeignKey("plants.id", ondelete="SET NULL"), nullable=True)

    # Core data
    image_urls = Column(JSON, nullable=False)
    latitude = Column(Numeric(10, 6))
    longitude = Column(Numeric(10, 6))
    weather_context = Column(Text)

    # AI output
    plant_species = Column(String)
    disease = Column(String)
    confidence = Column(String)
    analysis = Column(Text)
    action = Column(Text)
    mode_used = Column(String)
    uncertainty_notes = Column(Text)
    source_grounding_summary = Column(Text)
    tool_trace_summary = Column(Text)
    external_sources_used = Column(JSON)
    agent_trace = Column(JSON)

    # Timestamp
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="diagnoses")
    plant = relationship("Plant", back_populates="diagnoses")


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"

    id = Column(Integer, primary_key=True, index=True)
    source_name = Column(String, nullable=False)
    source_type = Column(String, nullable=False, default="json")
    source_url = Column(String, index=True)
    language = Column(String, default="en")
    license_info = Column(String)
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    chunks = relationship(
        "KnowledgeBaseChunk",
        back_populates="source",
        cascade="all, delete-orphan",
    )


class KnowledgeBaseChunk(Base):
    __tablename__ = "knowledge_base_chunks"

    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(
        Integer,
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    crop = Column(String, index=True)
    disease = Column(String, index=True)
    title = Column(String, nullable=False)
    chunk_text = Column(Text, nullable=False)
    chunk_index = Column(Integer, nullable=False, default=0)
    language = Column(String, default="en", index=True)
    metadata_json = Column(JSON, default=dict)
    embedding = Column(PgVector(KB_VECTOR_DIM), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    source = relationship("KnowledgeSource", back_populates="chunks")
