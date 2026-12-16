# AGENTS.md

## Project Overview
This repository is a full-stack plant disease diagnosis system.

Main stack:
- Backend: FastAPI + SQLAlchemy + PostgreSQL
- Frontend: React + Vite
- Diagnosis architecture: single_shot / pipeline / agent
- Current local knowledge base retrieval: keyword/token-overlap based
- Target upgrade: integrate open agricultural datasets and upgrade retrieval to vector search with pgvector

## Repository Structure
- `backend/`
  - `main.py`: FastAPI app entrypoint
  - `routers/`: auth and diagnosis routes
  - `core/agent/`: planner, orchestrator, tools, prompts, schemas
  - `database/`: SQLAlchemy connection and ORM models
  - `docs/knowledge_base/`: current local KB documents
  - `tests/`: backend tests
- `frontend/`
  - React + Vite UI
- `documents/`, `project report/`
  - supporting docs, not part of runtime

## Important Existing Runtime Paths
- Main backend entry: `backend/main.py`
- Main diagnosis route: `backend/routers/diagnose.py`
- Agent tool implementation: `backend/core/agent/tools.py`
- Agent planner: `backend/core/agent/planner.py`
- Orchestrator: `backend/core/agent/orchestrator.py`
- DB models: `backend/database/models.py`
- DB connection/init: `backend/database/connection.py`

## Current Retrieval Behavior
- `search_agri_knowledge_base()` currently uses local document loading + token overlap scoring
- This is not embedding-based retrieval
- Current goal is to preserve the tool interface while replacing internal retrieval with semantic vector retrieval

## Upgrade Goal
Implement an incremental upgrade with minimal disruption:
1. Add support for importing open agricultural knowledge data
2. Normalize and chunk documents
3. Generate embeddings
4. Store embeddings in PostgreSQL using pgvector
5. Upgrade `search_agri_knowledge_base()` to prefer vector retrieval
6. Keep fallback keyword retrieval for robustness
7. Keep frontend-compatible result fields and Agent trace behavior

## Constraints
- Do NOT rewrite the whole project
- Do NOT break existing diagnosis flow
- Keep `DiagnosisOrchestrator` and `DiagnosisAgentPlanner` call chain intact
- Minimize changes outside:
  - `backend/core/agent/tools.py`
  - `backend/database/models.py`
  - `backend/database/connection.py`
  - new migration files
  - new indexing/import scripts
  - new embedding/retrieval modules
- Keep existing API response shape stable as much as possible

## Preferred New Files
Expected additions may include:
- `backend/core/embeddings/base.py`
- `backend/core/embeddings/gemini_embeddings.py`
- `backend/core/knowledge_base/retriever.py`
- `backend/core/knowledge_base/indexer.py`
- `backend/scripts/import_open_agri_data.py`
- `backend/scripts/index_knowledge_base.py`
- `backend/scripts/backfill_embeddings.py`

## Environment
Expected future environment variables may include:
- `DATABASE_URL`
- `GEMINI_API_KEY`
- `EMBEDDING_PROVIDER`
- `KB_VECTOR_DIM`
- `KB_ENABLE_VECTOR_SEARCH`
- `KB_ENABLE_KEYWORD_FALLBACK`

## Development Rules
- Prefer SQLAlchemy ORM
- Prefer small, readable functions
- Add comments only where useful
- Avoid changing frontend unless absolutely necessary
- Keep backward compatibility for tool result format
- Preserve user-facing fields like title/source/snippet if possible

## Testing
Before and after changes, backend tests should be runnable.

Recommended backend test command:
```bash
cd backend
PYTHONPATH=. pytest -q tests