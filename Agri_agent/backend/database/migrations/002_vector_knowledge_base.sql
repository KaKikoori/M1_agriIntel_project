-- Semantic knowledge-base upgrade for open agriculture data + pgvector.
-- Safe to re-run on PostgreSQL where IF NOT EXISTS is supported.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS knowledge_sources (
    id SERIAL PRIMARY KEY,
    source_name VARCHAR NOT NULL,
    source_type VARCHAR NOT NULL DEFAULT 'json',
    source_url VARCHAR,
    language VARCHAR DEFAULT 'en',
    license_info VARCHAR,
    metadata_json JSON,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS knowledge_base_chunks (
    id SERIAL PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES knowledge_sources(id) ON DELETE CASCADE,
    crop VARCHAR,
    disease VARCHAR,
    title VARCHAR NOT NULL,
    chunk_text TEXT NOT NULL,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    language VARCHAR DEFAULT 'en',
    metadata_json JSON,
    embedding VECTOR(768),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_knowledge_sources_source_url
    ON knowledge_sources (source_url);

CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_source_id
    ON knowledge_base_chunks (source_id);

CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_crop
    ON knowledge_base_chunks (crop);

CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_language
    ON knowledge_base_chunks (language);

CREATE INDEX IF NOT EXISTS ix_knowledge_base_chunks_updated_at
    ON knowledge_base_chunks (updated_at);

-- Create the vector index after some rows have been loaded for better recall/latency tradeoffs.
CREATE INDEX IF NOT EXISTS idx_knowledge_base_chunks_embedding_ivfflat
    ON knowledge_base_chunks
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);
