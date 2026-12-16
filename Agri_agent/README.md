# AgriIntel: Evaluation-Centered Multimodal Agriculture Diagnosis

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![React](https://img.shields.io/badge/React-18.x-61DAFB?logo=react&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15.x-336791?logo=postgresql&logoColor=white)

**AgriIntel** is a full-stack agricultural diagnosis system built for both product delivery and research comparison. The backend now supports controlled experiments between:

- `single_shot` multimodal diagnosis
- `pipeline` fixed weather-grounded prompting
- `agent` retrieval-grounded tool-using diagnosis

This makes the project useful for studying how dynamic evidence acquisition can reduce hallucination, improve uncertainty handling, and expose interpretable diagnosis traces.

## Key Features

- Multimodal diagnosis from up to 3 plant images plus user notes.
- Configurable diagnosis modes under the same `POST /api/diagnose/` route.
- Tool-using multimodal agent with weather retrieval, local agriculture knowledge retrieval, and pluggable web search.
- Stable frontend-facing legacy fields: `plant_species`, `disease`, `confidence`, `analysis`, and `action`.
- Evaluation-facing fields such as `mode_used`, `source_grounding_summary`, `uncertainty_notes`, and `tool_trace_summary`.
- PostgreSQL-backed diagnosis history, dashboard stats, and optional trace persistence.
- Multilingual output support for current frontend languages.

## Why This Upgrade Matters

The original system already worked end-to-end, but it used a fixed pipeline:

1. upload images
2. force weather retrieval
3. inject static context
4. generate one final answer

The upgraded backend adds an explicit plan-act-observe loop for `agent` mode:

1. inspect multimodal input
2. decide whether external evidence is needed
3. call one tool
4. observe the result
5. continue or stop with a grounded final diagnosis

This is an algorithmic upgrade, not only prompt tuning. It changes how evidence is acquired and how diagnosis decisions are produced.

## Diagnosis Modes

### `single_shot`

- No weather injection.
- No retrieval.
- Useful as the unsupported multimodal baseline.

### `pipeline`

- Reuses forced weather grounding.
- Preserves the original fixed-context baseline.

### `agent`

- Lets the model decide whether to call:
  - `get_weather_history`
  - `search_agri_knowledge_base`
  - `search_web_agriculture`
- Records a concise tool trace for interpretability and evaluation.

## Backend Architecture

The new backend logic lives under `backend/core/agent/`:

- `schemas.py`: structured diagnosis, tool-call, and trace models
- `prompts.py`: mode-specific research-facing prompts
- `tools.py`: grounding tool adapters
- `llm_client.py`: model-provider abstraction
- `planner.py`: iterative plan-act-observe loop
- `orchestrator.py`: shared entrypoint for all diagnosis modes

See [backend/docs/agent_upgrade_notes.md](backend/docs/agent_upgrade_notes.md) for the full research framing and evaluation discussion.

## Configuration

Backend `.env` keys used by the upgraded system:

```env
DATABASE_URL=postgresql://postgres:password@localhost:5432/agriintel
GEMINI_API_KEY=your_key_here
JWT_SECRET=your_secret_here
DIAGNOSIS_MODE=pipeline
LLM_PROVIDER=gemini
DIAGNOSIS_MODEL=gemini-2.5-flash
AGENT_MAX_TOOL_ITERATIONS=4
AGENT_TOOL_TIMEOUT_SECONDS=10
WEB_SEARCH_PROVIDER=stub
AGRI_KB_DIR=backend/docs/knowledge_base
```

`DIAGNOSIS_MODE` sets the default backend behavior, and each request may optionally override it with multipart field `mode`.

## Running The Project

### With Docker (recommended)

```bash
cp .env.example .env   # then fill in GEMINI_API_KEY and JWT_SECRET
docker compose up --build
```

- Frontend: http://localhost:5173
- Backend API docs: http://localhost:8000/docs
- PostgreSQL with pgvector runs in the `db` service; data and uploads are kept in Docker volumes.

### Without Docker

### Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn main:app --reload
```

On startup, the backend creates missing tables and applies additive diagnosis-schema upgrades so local development stays runnable without a full migration framework.

### Frontend

```bash
cd frontend
npm install
npm run dev
```

## Research Notes

Suggested comparison settings:

- `single_shot`: unsupported multimodal generation
- `pipeline`: fixed weather-grounded prompting
- `agent`: selective tool use with explicit grounding traces

Suggested evaluation dimensions:

- grounding quality
- unsupported-claim or hallucination rate
- treatment recommendation reliability
- uncertainty handling and calibration
- tool efficiency and redundancy
- interpretability of tool trace

The backend persists enough metadata to support qualitative case studies as well as simple aggregate comparisons.
