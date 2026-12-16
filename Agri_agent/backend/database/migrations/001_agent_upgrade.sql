-- Additive schema update for evaluation-centered agent diagnosis support.
-- Safe to re-run on PostgreSQL because each column uses IF NOT EXISTS.

ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS mode_used VARCHAR(32);
ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS uncertainty_notes TEXT;
ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS source_grounding_summary TEXT;
ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS tool_trace_summary TEXT;
ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS external_sources_used JSON;
ALTER TABLE diagnoses ADD COLUMN IF NOT EXISTS agent_trace JSON;
