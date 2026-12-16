# Workspace-Grounded Project Explanation for `Project/Agri_agent`

This report is based only on files readable in the current VS Code workspace. `Project/Agri_agent` is treated as the runnable application root. Files such as `.docx`, screenshots, and other binary assets are mentioned only as present in the workspace; they are not used as evidence for runtime behavior.

## 1. Repository map

### Workspace root

- `/Users/mohuibing/Desktop/Project_M1S2` contains the Git repo root, a `.git` directory, some top-level documents such as `First meeting.docx`, and a `Project/` folder.
- Most runnable application code is under `Project/Agri_agent`.
- Other root-level files are supporting documents or images, not application entrypoints.

### `Project/Agri_agent`

- `README.md`: top-level project framing and run instructions.
- `backend/`: FastAPI app, database models, diagnosis orchestration, tests, local knowledge base docs, uploads, and helper scripts.
- `frontend/`: React + Vite single-page app for auth, diagnosis submission, history, dashboard, and diagnosis-evidence rendering.
- `documents/` and `project report/`: supporting reports and screenshots outside the runtime path.

### `Project/Agri_agent/backend`

- `main.py`: FastAPI startup, CORS, router registration, uploads mounting, and startup database initialization.
- `routers/`: HTTP endpoints for auth and diagnosis.
- `core/agent/`: the current multimodal diagnosis architecture.
- `core/agri_agent.py`: legacy-compatible wrapper around the newer `core.agent` modules.
- `database/`: SQLAlchemy engine/session setup, ORM models, and additive schema upgrade logic.
- `docs/`: research notes and the local agriculture knowledge base used by retrieval.
- `tests/`: backend behavioral tests for prompts, schemas, tools, planner/orchestrator, and Gemini client retry logic.
- `seed_data.py`: populates mock diagnosis history.
- `preparation_codes/`: local environment/model inspection helpers.
- `uploads/`: persisted uploaded image files served statically.

### `Project/Agri_agent/frontend`

- `src/main.jsx`: React bootstrap and `GoogleOAuthProvider` wrapper.
- `src/App.jsx`: router configuration and protected-route gate.
- `src/pages/`: page-level UI for home, auth, workspace, history, and dashboard.
- `src/components/`: reusable diagnosis evidence renderer plus an apparently unused `Navbar.jsx`.
- `src/utils/diagnosisDisplay.js`: frontend normalization layer for backend diagnosis payloads and PDF generation.
- Tooling/config files: `package.json`, `vite.config.js`, `tailwind.config.js`, `postcss.config.js`, `eslint.config.js`, `index.html`.

### Research/report/test-image folders outside the runnable app

- `Project/Agri_agent/project report/`: screenshots of frontend/backend structure and UI.
- `Project/test/`: example test images and screenshots.
- `Project/Agri_agent/documents/`: development-process documents and screenshots.
- These folders are present in the workspace, but the runnable app does not import them in code.

## 2. Project overview

Implemented in code, this is a full-stack plant-diagnosis application with:

- a FastAPI backend in `backend/main.py`,
- a React frontend in `frontend/src/App.jsx`,
- PostgreSQL persistence configured in `backend/database/connection.py`,
- JWT-based auth in `backend/routers/auth.py`,
- a diagnosis API in `backend/routers/diagnose.py`,
- and a multimodal diagnosis engine centered on `backend/core/agent/orchestrator.py`.

The core product behavior is:

- users register and log in through `/api/auth/register` and `/api/auth/login`,
- authenticated users upload up to three plant images plus notes from `frontend/src/pages/Workspace.jsx`,
- the backend stores those images under `backend/uploads/`,
- `routers/diagnose.py::diagnose_plant()` builds a `core.agent.schemas.DiagnosisInput`,
- `core.agent.orchestrator.DiagnosisOrchestrator.run_diagnosis()` selects one of three diagnosis modes,
- the final diagnosis is normalized into a stable JSON shape using `FinalDiagnosis.normalized()`,
- qualifying results are persisted to `database.models.Diagnosis`,
- and the frontend renders both legacy fields and newer evidence/grounding metadata through `frontend/src/utils/diagnosisDisplay.js` and `frontend/src/components/DiagnosisEvidenceSection.jsx`.

The README and `backend/docs/agent_upgrade_notes.md` frame the project as both a product and a research comparison platform. That framing is partly implemented in code: the mode system (`single_shot`, `pipeline`, `agent`), trace persistence, grounding summaries, uncertainty notes, and tests all exist. Some broader research aspirations mentioned in docs, such as richer retrieval expansion, are not yet implemented.

## 3. Architecture overview

### API startup and routing

- `backend/main.py` creates `FastAPI(title="Agri AI - Intelligent Agriculture Diagnosis System")`.
- It mounts `/uploads` using `StaticFiles(directory="uploads")`.
- It enables CORS only for `http://localhost:5173` and `http://127.0.0.1:5173`.
- It includes `routers.auth.router` and `routers.diagnose.router`.
- On startup it calls `database.connection.init_database()` inside `startup_event()`.

### Auth flow

- `backend/routers/auth.py` defines:
- `UserRegister`: Pydantic request model for registration.
- `hash_password()` and `verify_password()`: bcrypt helpers via `passlib`.
- `create_access_token()`: JWT creator using `JWT_SECRET`.
- `register()`: inserts a new `models.User`.
- `login()`: validates credentials and returns `{"access_token": ..., "token_type": "bearer"}`.
- `get_current_user()`: decodes the bearer token and returns a compatibility dict with `id`, `email`, and `lang`.

### Diagnosis route lifecycle

- `backend/routers/diagnose.py` owns the HTTP diagnosis lifecycle.
- `get_orchestrator()` memoizes a single `DiagnosisOrchestrator` instance using `@lru_cache(maxsize=1)`.
- `diagnose_plant()`:
- persists up to three uploaded files into `uploads/`,
- builds `DiagnosisInput(image_paths, notes, lang, plant_name, lat, lng, requested_mode)`,
- delegates to `DiagnosisOrchestrator.run_diagnosis()`,
- converts the returned `FinalDiagnosis` to JSON,
- filters clearly invalid outputs with a heuristic that checks for `"0%"`, `"无法识别"`, and `"无法诊断"`,
- normalizes stored treatment text with `normalize_action()`,
- normalizes trace summaries with `normalize_tool_trace_summary()`,
- writes a `models.Diagnosis` row when the result is accepted.
- The same router also implements `get_diagnosis_history()`, `delete_diagnosis()`, and `get_diagnosis_stats()`.

### Shared contracts

- `backend/core/agent/schemas.py` is the contract hub.
- `DiagnosisMode` defines the three modes.
- `DiagnosisInput` is the unified request payload and includes `has_coordinates()`.
- `ToolDefinition`, `ToolArguments`, `ToolCall`, and `ToolResult` describe tool exposure and execution.
- `AgentStep` and `AgentTrace` define interpretable planning traces.
- `PlannerDecision` enforces the planner’s two-branch output: exactly one of `tool_call` or `final_answer`.
- `FinalAnswerDraft` is a compact planner-stage answer.
- `FinalDiagnosis` is the frontend-facing and evaluation-facing final schema.
- `DiagnosisRunResult` packages `final_diagnosis`, `agent_trace`, and optional `weather_context`.

### Mode-specific execution

- `backend/core/agent/orchestrator.py` is the stable orchestration entrypoint.
- `resolve_diagnosis_mode()` chooses the effective mode from request override or `DIAGNOSIS_MODE`.
- `DiagnosisOrchestrator._run_single_shot()` performs one direct LLM call with no retrieval.
- `DiagnosisOrchestrator._run_pipeline()` optionally forces one weather lookup, then performs one LLM call.
- `DiagnosisOrchestrator._run_agent()` delegates to `DiagnosisAgentPlanner.run()`.
- After the run, the orchestrator extracts weather context, external sources, and a user-facing tool trace summary, then calls `FinalDiagnosis.normalized()`.

### Agent loop

- `backend/core/agent/planner.py::DiagnosisAgentPlanner.run()` implements the plan-act-observe loop.
- Each iteration:
- builds tool-observation blocks from prior steps,
- asks the LLM for a `PlannerDecision`,
- either stops with `FinalAnswerDraft`,
- or validates and executes one tool request via `GroundingToolbox`,
- records an `AgentStep`,
- and repeats up to `AGENT_MAX_TOOL_ITERATIONS`.
- If the loop exits without a final diagnosis, `_generate_forced_final_answer()` asks for a `FinalDiagnosis`.
- If that also fails, `_fallback_final_answer()` returns a localized conservative fallback.

### Tool implementations

- `backend/core/agent/tools.py::GroundingToolbox` exposes three tools:
- `get_weather_history()`: calls Open-Meteo archive API.
- `search_agri_knowledge_base()`: lightweight local retrieval over markdown/txt/json docs.
- `search_web_agriculture()`: currently a truthful stub unless another provider is implemented.
- `available_tools()` conditionally includes weather only when `DiagnosisInput.has_coordinates()` is true.
- `execute_tool()` dispatches backend tool execution from model-proposed `ToolCall`.

### LLM provider abstraction

- `backend/core/agent/llm_client.py` defines abstract `MultimodalLLMClient`.
- `GeminiLLMClient` is the only implemented provider.
- It uploads images to Gemini, requests JSON-structured output, retries some transient failures, and deletes uploaded files in a `finally` block.
- `create_default_llm_client()` currently supports only `LLM_PROVIDER=gemini`.

### Persistence

- `backend/database/connection.py` defines `engine`, `SessionLocal`, `Base`, `get_db()`, and `init_database()`.
- `backend/database/models.py` defines `User`, `Plant`, and `Diagnosis`.
- `Diagnosis` stores both legacy UI fields (`plant_species`, `disease`, `confidence`, `analysis`, `action`) and newer research/evaluation fields (`mode_used`, `uncertainty_notes`, `source_grounding_summary`, `tool_trace_summary`, `external_sources_used`, `agent_trace`).
- `backend/database/migrations/001_agent_upgrade.sql` mirrors the additive columns that `init_database()` also applies at startup.

### Frontend request/render path

- `frontend/src/pages/Workspace.jsx` collects files, notes, plant name, and optional location, then sends a multipart request to `POST /api/diagnose/`.
- The backend response is stored as `diagnosisResult`.
- `frontend/src/utils/diagnosisDisplay.js::getDiagnosisViewModel()` normalizes raw backend fields for UI rendering.
- `frontend/src/components/DiagnosisEvidenceSection.jsx` renders mode, weather, external sources, grounding summary, tool trace, and uncertainty notes.
- `frontend/src/utils/diagnosisDisplay.js::buildPdfHtml()` renders the same normalized result into a PDF-ready HTML string used by `html2pdf.js`.

## 4. File-by-file explanation

### Backend entrypoints and routes

- `backend/main.py`: FastAPI bootstrap; mounts `/uploads`, enables CORS, includes auth/diagnosis routers, and runs `init_database()` on startup.
- `backend/routers/auth.py`: auth API. Key functions are `register()`, `login()`, and `get_current_user()`. Uses `JWT_SECRET`, `OAuth2PasswordBearer`, and bcrypt hashing.
- `backend/routers/diagnose.py`: diagnosis API. Key functions are `diagnose_plant()`, `get_diagnosis_history()`, `delete_diagnosis()`, and `get_diagnosis_stats()`. Also contains helper functions `looks_like_instruction()`, `_normalize_action_candidate()`, `normalize_action()`, and `normalize_tool_trace_summary()` to clean LLM output before persistence.
- `backend/routers/__init__.py`: empty package marker.

### Core diagnosis stack

- `backend/core/agri_agent.py`: legacy compatibility wrapper. `analyze_plant_disease_async()` and `analyze_plant_disease()` still expose the older interface, but internally call newer prompt builders and the shared LLM client.
- `backend/core/agent/__init__.py`: re-exports `DiagnosisInput`, `DiagnosisMode`, `DiagnosisOrchestrator`, `DiagnosisRunResult`, `FinalDiagnosis`, and `resolve_diagnosis_mode`.
- `backend/core/agent/schemas.py`: all structured contracts for inputs, planner outputs, traces, and final results. Important methods include `DiagnosisInput.has_coordinates()`, `ToolArguments.to_payload()`, `AgentTrace.summary_lines()`, `AgentTrace.text_summary()`, `FinalAnswerDraft.to_final_diagnosis()`, and `FinalDiagnosis.normalized()`.
- `backend/core/agent/prompts.py`: prompt builders. Important functions are `get_target_language()`, `build_single_shot_prompt()`, `build_pipeline_prompt()`, `build_agent_system_prompt()`, and `build_agent_turn_prompt()`. The file encodes the three diagnosis algorithms as distinct prompting contracts.
- `backend/core/agent/llm_client.py`: provider-neutral abstraction plus Gemini implementation. Key methods are `GeminiLLMClient.generate_structured_output()`, `_generate_structured_output_sync()`, `_parse_response()`, `_should_retry()`, and `create_default_llm_client()`.
- `backend/core/agent/tools.py`: grounding tools. Key methods are `GroundingToolbox.available_tools()`, `execute_tool()`, `get_weather_history()`, `search_web_agriculture()`, `search_agri_knowledge_base()`, and `_load_kb_chunks()`. Helper functions `_read_text_file()`, `_extract_title()`, `_split_into_chunks()`, `_tokenize()`, and `_score_tokens()` implement the local retrieval pipeline.
- `backend/core/agent/planner.py`: agent loop. Key methods are `DiagnosisAgentPlanner.run()`, `_execute_tool_with_cache()`, `_generate_forced_final_answer()`, `_build_observation_blocks()`, `_fallback_final_answer()`, `_upgrade_planner_final_answer()`, and the standalone `build_user_facing_tool_trace_summary()`.
- `backend/core/agent/orchestrator.py`: diagnosis mode controller. Key functions and methods are `resolve_diagnosis_mode()`, `DiagnosisOrchestrator.run_diagnosis()`, `_run_single_shot()`, `_run_pipeline()`, `_run_agent()`, `_extract_weather_context()`, `_extract_external_sources()`, and `_resolve_user_facing_trace_summary()`.
- `backend/core/__init__.py`: empty package marker.

### Database and migration layer

- `backend/database/connection.py`: SQLAlchemy engine/session setup. `init_database()` creates tables and applies additive `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` statements for diagnosis research fields.
- `backend/database/models.py`: ORM models. `User` stores auth basics and relationships. `Plant` exists but is not actively used by current frontend flows. `Diagnosis` stores uploads, geolocation, diagnosis output, and trace metadata.
- `backend/database/utils.py`: separate JWT/password utility module. It defines `get_password_hash()`, `verify_password()`, and `create_access_token()`, but current route code in `routers/auth.py` does not import these helpers. It also reads `SECRET_KEY`, not `JWT_SECRET`, which creates configuration drift.
- `backend/database/__init__.py`: empty package marker.
- `backend/database/migrations/001_agent_upgrade.sql`: manual SQL equivalent of the additive diagnosis-column upgrades applied at startup.

### Backend support scripts

- `backend/seed_data.py`: inserts 30 randomized mock `Diagnosis` rows for the first user in the database. Helpful for populating dashboard/history views.
- `backend/preparation_codes/check_setup.py`: standalone environment checker for PostgreSQL, pgvector presence, and Gemini connectivity.
- `backend/preparation_codes/find_model.py`: small script that lists embedding-capable Gemini models through `google.generativeai`.
- `backend/preparation_codes/listmodel.py`: similar model-listing helper using the newer `google.genai.Client`.
- `backend/preparation_codes/__init__.py`: empty package marker.

### Backend docs and local knowledge base

- `backend/docs/agent_upgrade_notes.md`: design note describing the shift from fixed weather injection to a tool-using agent. Much of its mode comparison and evaluation framing is implemented; future-tool expansion remains aspirational.
- `backend/docs/knowledge_base/tomato_late_blight_reference.md`: short late-blight reference with weather-dependent grounding cues.
- `backend/docs/knowledge_base/cucumber_powdery_mildew_note.md`: powdery mildew note stressing airflow and cautious interpretation.
- `backend/docs/knowledge_base/rice_bacterial_leaf_blight_summary.md`: guidance for cautious diagnosis and uncertainty handling when image evidence is weak.
- `backend/docs/knowledge_base/integrated_disease_management_notes.md`: advice about grounding, interpretability, and tool-trace usefulness.

### Tests

- `backend/tests/test_agent_prompts_and_modes.py`: validates mode resolution and prompt strictness. This is strong evidence that JSON-only planner contracts are intentionally enforced.
- `backend/tests/test_agent_tools_and_schemas.py`: validates KB search, web-search stub behavior, weather normalization, schema behavior, planner branch validation, action normalization, and trace normalization.
- `backend/tests/test_agent_planner_and_orchestrator.py`: validates malformed-planner fallback, compact planner final answers, localized fallback behavior, cached redundant tool calls, orchestrator normalization, and localized baseline trace messages.
- `backend/tests/test_agent_llm_client.py`: validates Gemini retry behavior, including retryable `503` handling and refusal to retry non-retryable schema errors.

### Frontend runtime files

- `frontend/src/main.jsx`: mounts the React app and wraps it in `GoogleOAuthProvider` using `VITE_GOOGLE_CLIENT_ID`. No Google login UI is implemented in `Auth.jsx`, so the provider is present but currently unused in visible app behavior.
- `frontend/src/App.jsx`: defines routes for `/`, `/auth`, `/workspace`, `/history`, and `/dashboard`, with `ProtectedRoute` checking `localStorage.getItem('access_token')`.
- `frontend/src/i18n.js`: inline translation resources for English, Chinese, and French. The diagnosis UI labels for grounding/evidence are wired here.
- `frontend/src/pages/Home.jsx`: landing page. Uses `access_token` from local storage to decide whether to route the CTA to `/workspace` or `/auth`.
- `frontend/src/pages/Auth.jsx`: login/register page. `handleSubmit()` calls backend auth endpoints, stores `access_token` on login, and switches between login and register modes locally.
- `frontend/src/pages/Workspace.jsx`: core diagnosis UI. Collects images, notes, plant name, language, and optional location. `handleGetLocation()` first tries browser geolocation, then falls back to `https://ipapi.co/json/`. `handleDiagnose()` posts multipart data to `http://127.0.0.1:8000/api/diagnose/`.
- `frontend/src/pages/History.jsx`: loads `GET /api/diagnose/history`, renders diagnosis cards, and allows deletion through `DELETE /api/diagnose/{diag_id}`.
- `frontend/src/pages/Dashboard.jsx`: loads `GET /api/diagnose/stats` and renders line/pie charts via `recharts`.
- `frontend/src/components/DiagnosisEvidenceSection.jsx`: renders the richer evidence view for diagnosis mode, weather context, external sources, grounding summary, tool trace summary, and uncertainty notes.
- `frontend/src/components/Navbar.jsx`: appears unused by the current route tree. It also uses different storage keys (`agri_token`, `agri_user_email`) than the rest of the frontend (`access_token`), which strongly suggests it is leftover or disconnected code.
- `frontend/src/utils/diagnosisDisplay.js`: defensive frontend normalization layer. Important functions are `hasDisplayValue()`, `getLocalizedModeLabel()`, `formatWeatherContext()`, `normalizeExternalSources()`, `normalizeTraceItems()`, `getDiagnosisViewModel()`, and `buildPdfHtml()`.

### Frontend tooling/config files

- `frontend/package.json`: Vite React app dependencies. It includes sensible dependencies like `axios`, `react-router-dom`, `recharts`, and `framer-motion`, but also suspicious extras such as `"axois"` and `"vue-router"` that are not used by the current React code.
- `frontend/vite.config.js`: Vite config forcing port `5173` with `strictPort: true`.
- `frontend/tailwind.config.js`: standard content globs; light config only.
- `frontend/postcss.config.js`: uses `@tailwindcss/postcss`.
- `frontend/eslint.config.js`: ESLint flat config for JS/JSX with React hooks and Vite refresh rules.
- `frontend/index.html`: Vite HTML shell.
- `frontend/src/App.css`: appears to be leftover Vite starter CSS. It is readable, but `App.jsx` does not import it.
- `frontend/src/index.css`: empty.

### Trivial or empty package files

- `backend/__init__.py`, `backend/core/__init__.py`, `backend/database/__init__.py`, `backend/preparation_codes/__init__.py`, and `backend/routers/__init__.py` are empty package markers and do not add runtime behavior.

## 5. Full diagnosis workflow

### Request entry

1. The user reaches `frontend/src/pages/Workspace.jsx`.
2. They choose up to three images in `handleImageChange()`.
3. They may add `plantName`, `userNotes`, and optionally location via `handleGetLocation()`.
4. `handleDiagnose()` assembles a `FormData` payload with:
- repeated `files`,
- `notes`,
- `lang`,
- `plant_name`,
- optionally `lat` and `lng`.
5. It sends the request to `POST http://127.0.0.1:8000/api/diagnose/` with `Authorization: Bearer <access_token>`.

### Backend route processing

6. `backend/routers/diagnose.py::diagnose_plant()` authenticates via `get_current_user()` and receives a DB session from `get_db()`.
7. It writes each uploaded file into `backend/uploads/` with a UUID filename, preserving the original extension or defaulting to `.jpg`.
8. It builds `DiagnosisInput` with local file paths stripped of the leading `/`.
9. It calls `get_orchestrator().run_diagnosis(diagnosis_input)`.

### Mode resolution and execution

10. `DiagnosisOrchestrator.run_diagnosis()` calls `resolve_diagnosis_mode(payload.requested_mode)`.
11. If `requested_mode` is missing, it falls back to `DIAGNOSIS_MODE`; otherwise it validates one of `single_shot`, `pipeline`, or `agent`.
12. Depending on the mode:
- `single_shot`: `build_single_shot_prompt()` and one LLM call.
- `pipeline`: optional forced `get_weather_history()` call, then `build_pipeline_prompt()` and one LLM call.
- `agent`: `DiagnosisAgentPlanner.run()`.

### Agent-mode execution path

13. `DiagnosisAgentPlanner.run()` exposes tools through `GroundingToolbox.available_tools(payload)`.
14. It repeatedly asks the model for a `PlannerDecision`.
15. If the model returns `decision_type="tool_call"`, the backend executes exactly one tool.
16. Tool outputs are wrapped in `ToolResult`, cached by serialized arguments, and appended as `AgentStep`s.
17. If the model returns `decision_type="final_answer"`, the planner upgrades `FinalAnswerDraft` into `FinalDiagnosis`.
18. If planning fails, a malformed decision is returned, an unavailable tool is requested, or the loop reaches its limit, `_generate_forced_final_answer()` attempts one final `FinalDiagnosis` generation.
19. If that fails too, `_fallback_final_answer()` produces a localized safe fallback.

### Post-processing and persistence

20. The orchestrator extracts weather context and external sources from the trace and normalizes the final output with `FinalDiagnosis.normalized()`.
21. `diagnose_plant()` converts that to JSON and checks for clearly invalid/non-plant markers.
22. For accepted results, it inserts a `models.Diagnosis` row with:
- upload URLs,
- coordinates and weather context,
- legacy diagnosis fields,
- mode/tracing/grounding metadata,
- raw `agent_trace`.
23. The route returns the normalized diagnosis payload to the frontend.

### Frontend rendering

24. `Workspace.jsx` stores the response as `diagnosisResult`.
25. `diagnosisDisplay.js::getDiagnosisViewModel()` normalizes plant name, disease, confidence, analysis, action, mode label, weather, external sources, trace items, and uncertainty notes.
26. The main report card in `Workspace.jsx` displays legacy fields.
27. `DiagnosisEvidenceSection.jsx` displays the richer evidence and agent metadata when present.
28. `buildPdfHtml()` can export the same normalized view to PDF.

### History and stats workflow

29. `History.jsx` calls `GET /api/diagnose/history` and renders past `Diagnosis` rows.
30. `Dashboard.jsx` calls `GET /api/diagnose/stats`, which uses grouped SQLAlchemy queries in `get_diagnosis_stats()` to return top diseases and daily counts.

## 6. Agent / planner / tool-use logic

### Mode definitions as coded

- `single_shot` is the unsupported baseline. `build_single_shot_prompt()` explicitly instructs the model not to use external tools or invent weather or references.
- `pipeline` is the fixed-context baseline. `DiagnosisOrchestrator._run_pipeline()` forces weather retrieval when coordinates exist, then injects that summary into `build_pipeline_prompt()`.
- `agent` is the selective-evidence mode. `DiagnosisAgentPlanner.run()` gives the model tool visibility and asks it to decide whether another observation is needed.

### Planner output contract

- The planner must emit a `PlannerDecision`.
- `PlannerDecision.validate_matching_branch()` enforces that exactly one branch is populated:
- if `decision_type == "tool_call"`, `tool_call` must exist and `final_answer` must be `None`;
- if `decision_type == "final_answer"`, `final_answer` must exist and `tool_call` must be `None`.
- `prompts.py` reinforces this with explicit JSON-only examples and repeated instructions not to output markdown or extra text.

### Available tools

- `GroundingToolbox.available_tools()` always exposes:
- `search_agri_knowledge_base`
- `search_web_agriculture`
- It conditionally exposes `get_weather_history` only when coordinates are present.

### Tool behavior

- `get_weather_history()` calls Open-Meteo archive API and summarizes seven-day average temperature and total rainfall.
- `search_agri_knowledge_base()` performs token-overlap retrieval over local markdown/txt/json files under `backend/docs/knowledge_base/`.
- `search_web_agriculture()` currently returns an unavailable-but-truthful empty result when `WEB_SEARCH_PROVIDER=stub`. Other providers are declared as not implemented.

### Caching and redundancy control

- `_execute_tool_with_cache()` in `planner.py` serializes `tool_name` plus arguments into a JSON cache key.
- Repeated identical tool calls return the cached `ToolResult` with `cached=True`.
- `trace.redundant_calls_count` increments for redundant calls.
- Tests in `test_agent_planner_and_orchestrator.py` confirm this behavior.

### Failure handling

- Planner model call failure records an `AgentStep` with `tool_name="planner"` and a localized public rationale.
- Malformed planner decisions are detected even after structured parsing and trigger a forced final answer.
- Unavailable tool requests are recorded and terminate the loop.
- Final answer generation failure returns a localized conservative fallback via `_fallback_final_answer()`.
- `build_user_facing_tool_trace_summary()` converts backend traces into safe, localized summaries for frontend display.

## 7. Research / algorithm interpretation

### What is actually implemented

Implemented in code, the project is a controlled comparison between three diagnosis strategies under one API:

- `single_shot`: one multimodal generation pass using images and notes only.
- `pipeline`: one generation pass with forced weather grounding when coordinates exist.
- `agent`: an iterative plan-act-observe loop where the model may request one tool at a time.

This is not just wording in `README.md`; it is concretely encoded by:

- `DiagnosisMode` in `schemas.py`,
- `resolve_diagnosis_mode()` in `orchestrator.py`,
- separate prompt builders in `prompts.py`,
- separate execution branches in `DiagnosisOrchestrator`,
- planner traces in `AgentTrace`,
- and persisted research fields on `models.Diagnosis`.

### What the retrieval layer really is

- The knowledge-base search is not embedding search, pgvector search, or semantic reranking.
- `GroundingToolbox.search_agri_knowledge_base()` tokenizes queries and chunk text with `_tokenize()`, scores simple token overlap with `_score_tokens()`, and returns the top matches.
- The current corpus is very small: four readable markdown notes in `backend/docs/knowledge_base/`.
- `check_setup.py` checks for `pgvector`, and `find_model.py` lists embedding-capable models, but no vector-retrieval path is wired into the runtime diagnosis engine.

### What web search really is

- The README describes pluggable web search, and the code supports that idea structurally.
- In current runtime code, `search_web_agriculture()` is effectively a truthful stub when `WEB_SEARCH_PROVIDER` is left as `stub`.
- It returns `status="unavailable"` plus an empty result set instead of pretending to have searched the web.

### What the docs say versus what code does

- `README.md` and `backend/docs/agent_upgrade_notes.md` accurately describe the broad architecture change from fixed weather injection to selective tool use.
- The docs also position the project as a research platform for grounding quality, hallucination reduction, uncertainty handling, and interpretability.
- Those goals are partially implemented through:
- explicit modes,
- trace persistence,
- uncertainty notes,
- external-source extraction,
- and tests.
- Future-tool expansion mentioned in `agent_upgrade_notes.md` remains design intent, not current behavior.

### Test-backed behavioral claims

The tests provide strong evidence for several non-obvious runtime behaviors:

- malformed planner output falls back to forced final answer: `test_planner_forces_final_answer_after_malformed_decision()`
- planner can return a compact `FinalAnswerDraft`: `test_planner_accepts_compact_final_answer_draft()`
- fallback output is localized in Chinese and English: `test_planner_failure_path_localizes_fallback_output_in_chinese()` and `_in_english()`
- redundant tool calls are cached: `test_redundant_tool_calls_are_marked_cached()`
- prompt contracts are intentionally strict JSON-only interfaces: `test_agent_planner_prompts_enforce_strict_json_contract()` and `test_agent_final_answer_only_prompts_forbid_planner_wrapper_fields()`
- schema normalization backfills legacy fields: `test_final_diagnosis_normalization_backfills_legacy_fields()`
- Gemini client retries transient failures but not schema-compatibility errors: tests in `test_agent_llm_client.py`

## 8. Fragile areas / debugging hotspots

### Environment and configuration sensitivity

- `backend/core/agent/llm_client.py` requires `GEMINI_API_KEY` for live Gemini runs.
- `backend/database/connection.py` uses `DATABASE_URL`, but also includes a hardcoded fallback DSN.
- `backend/routers/auth.py` uses `JWT_SECRET`.
- `backend/database/utils.py` uses `SECRET_KEY` instead, which is a separate env name and a potential source of confusion.
- `backend/core/agent/orchestrator.py` uses `DIAGNOSIS_MODE`.
- `backend/core/agent/llm_client.py` uses `LLM_PROVIDER`, but only `"gemini"` is implemented.

### Import-path/test-runner friction

- Running `pytest -q tests` from `Project/Agri_agent/backend` failed in this workspace with `ModuleNotFoundError: No module named 'core.agent'`.
- Running `PYTHONPATH=. pytest -q tests` from the same directory succeeded with `37 passed`.
- This means the tests are valid, but local execution depends on Python path setup rather than package installation.

### Auth/token inconsistency

- Active frontend flows use `access_token`:
- `App.jsx`,
- `Home.jsx`,
- `Auth.jsx`,
- `Workspace.jsx`,
- `History.jsx`,
- `Dashboard.jsx`.
- `frontend/src/components/Navbar.jsx` instead uses `agri_token`, `agri_user_id`, and `agri_user_email`.
- `Navbar.jsx` is also not used by the current route tree, which suggests it is stale code and a likely maintenance trap.

### Mixed secret handling

- `routers/auth.py` signs and decodes tokens with `JWT_SECRET`.
- `database/utils.py` signs tokens with `SECRET_KEY`.
- Because the active route layer uses `routers/auth.py`, `database/utils.py` is not authoritative for current auth behavior, but the mismatch is still a bug-prone hotspot if someone starts using the utility module.

### Hardcoded frontend network assumptions

- `Auth.jsx`, `Workspace.jsx`, `History.jsx`, and `Dashboard.jsx` hardcode `http://127.0.0.1:8000`.
- `Workspace.jsx::handleGetLocation()` falls back to `https://ipapi.co/json/` when browser geolocation is unavailable.
- These hardcoded endpoints make the frontend environment-sensitive and harder to deploy without edits.

### LLM-output cleanup and persistence heuristics

- `routers/diagnose.py::looks_like_instruction()` filters out prompt-like action text such as “Provide diagnosis and recommended actions...”.
- `normalize_action()` tries several fallback fields to salvage final treatment text.
- `normalize_tool_trace_summary()` joins list-style traces safely.
- The route skips DB persistence for outputs that look clearly invalid/non-plant using string heuristics rather than a stronger schema or classifier.
- These are pragmatic guards, but they are also brittle and language-dependent.

### Relative paths and file serving

- `main.py` mounts `StaticFiles(directory="uploads")`.
- `diagnose.py` writes files to `Path("uploads")`.
- This works when the backend process runs from `Project/Agri_agent/backend`, but is sensitive to working directory assumptions.

### Localized fallbacks versus raw debug traces

- `planner.py` deliberately keeps internal errors in logs and backend traces while returning localized, safer summaries to users.
- This is good for presentation, but it means debugging often requires inspecting the stored `agent_trace` JSON rather than only reading the frontend evidence section.

## 9. Advisor-friendly explanation

At a high level, this project is not just a plant-disease classifier. It is a working web application that compares three different ways of doing multimodal agricultural diagnosis under the same user-facing API.

The backend starts in `backend/main.py`, authenticates users through `backend/routers/auth.py`, receives diagnosis requests through `backend/routers/diagnose.py`, and then passes each case into `backend/core/agent/orchestrator.py`. That orchestrator can run the case in one of three modes:

- `single_shot`: the model sees images and notes only;
- `pipeline`: the backend always injects weather context when coordinates are available;
- `agent`: the model decides whether it needs weather, local knowledge-base evidence, or web evidence before finalizing the answer.

The important research contribution is in `backend/core/agent/planner.py`. Instead of always forcing the same fixed context into the prompt, the system can run a small plan-act-observe loop: inspect the case, request one external tool if needed, observe the result, and then either request another tool or stop with a diagnosis. Every step is recorded in `AgentTrace`, and the final database row stores not just the diagnosis, but also uncertainty notes, grounding summaries, external sources, and the trace itself.

On the frontend, `frontend/src/pages/Workspace.jsx` collects images and notes, while `frontend/src/utils/diagnosisDisplay.js` and `frontend/src/components/DiagnosisEvidenceSection.jsx` render both the traditional diagnosis fields and the richer evidence metadata. This makes the system useful both as a practical demo and as an advisor-friendly comparison platform: you can show not only what the model concluded, but also whether it used weather, whether it consulted local agronomy notes, whether it avoided unnecessary tool calls, and how it handled uncertainty.

In short, the codebase already implements a real transition from static prompting to interpretable, retrieval-aware diagnosis. The strongest evidence for that claim is not only in the README, but in the actual execution path across `orchestrator.py`, `planner.py`, `tools.py`, `schemas.py`, and the backend test suite, which passed in this workspace with `PYTHONPATH=. pytest -q tests`.
