"""Prompt builders for baseline and agent diagnosis modes.

The prompts intentionally encode three different algorithms:
- single_shot: unsupported single-pass multimodal generation
- pipeline: fixed backend-injected context
- agent: iterative evidence acquisition through tool use

This separation is important for later experimental comparison.
"""

from __future__ import annotations

from typing import Iterable

from core.agent.schemas import DiagnosisInput, ToolDefinition


LANGUAGE_MAP = {
    "zh": "Chinese (Simplified)",
    "en": "English",
    "jp": "Japanese",
    "fr": "French",
    "de": "German",
}

PLANNER_TOOL_CALL_EXAMPLE = r"""
{
  "decision_type": "tool_call",
  "public_rationale": "I need grounded treatment guidance before giving management advice.",
  "tool_call": {
    "tool_name": "search_agri_knowledge_base",
    "arguments": {
      "query": "tomato powdery mildew treatment",
      "top_k": 5
    },
    "rationale": "A knowledge-base lookup can ground disease interpretation, differential diagnosis, and treatment recommendations."
  },
  "final_answer": null
}
""".strip()

PLANNER_FINAL_ANSWER_EXAMPLE = r"""
{
  "decision_type": "final_answer",
  "public_rationale": "The visible symptoms and retrieved references are sufficient for a grounded diagnosis.",
  "tool_call": null,
  "final_answer": {
    "is_plant": true,
    "plant_confidence": 0.97,
    "plant_species": "Grape",
    "disease": "Leaf spot",
    "confidence": "Medium",
    "analysis": "Suspected disease:\nThe lesions are most consistent with grape leaf spot.\n\nImage evidence:\nVisible brown circular lesions with surrounding yellowing support a foliar fungal disease pattern.\n\nExternal knowledge evidence:\nRetrieved agriculture references describe similar lesion appearance, humid-weather risk, and sanitation-focused management for grape leaf spot and related diseases.\n\nDifferential diagnosis:\nDowny mildew and black rot remain alternatives, but the current image shows fewer oil-soaked or sharply black rot features.\n\nFavorable conditions or risk factors:\nHumid and warm conditions favor fungal spread according to the retrieved agriculture references.\n\nManagement recommendations:\nThe report should combine sanitation, airflow improvement, and timely fungicide guidance.\n\nUncertainty:\nA closer lesion image and underside leaf view would improve certainty.",
    "action": "1. Remove heavily infected leaves and fallen debris.\n2. Improve canopy airflow and reduce long leaf-wetness periods.\n3. If disease pressure stays high, follow a locally approved fungicide program.\n4. Re-check new leaves within 5 to 7 days.",
    "uncertainty_notes": "The diagnosis is still limited by image angle and the lack of underside leaf details."
  }
}
""".strip()


PLANT_GATE_INSTRUCTION = """
Plant validation gate (always apply first):
- Set `is_plant` to false if the images do not show a real plant or plant part
  (for example furniture, people, animals, screenshots, or drawings).
- Set `plant_confidence` to a number between 0 and 1 for how confident you are that
  the images show a real plant.
- When `is_plant` is false, do not invent a species or disease: keep the report short
  and explain that a plant image is required.
""".strip()


def get_target_language(lang: str) -> str:
    return LANGUAGE_MAP.get((lang or "zh").lower(), "Chinese (Simplified)")


def build_single_shot_prompt(payload: DiagnosisInput) -> tuple[str, str]:
    """Prompt for the unsupported single-pass baseline."""

    target_language = get_target_language(payload.lang)
    system_prompt = f"""
You are an agricultural diagnosis assistant participating in a research comparison.
This run is the single_shot baseline: do not use external tools, do not assume missing evidence,
and do not invent weather, treatment validation, or web references that were not provided.

Return only structured JSON in {target_language}. Keep claims cautious when the images are ambiguous.
Populate both legacy fields (`analysis`, `action`) and evaluation fields (`reasoning_summary`,
`evidence`, `uncertainty_notes`, `recommended_actions`, `disclaimers`).

{PLANT_GATE_INSTRUCTION}
"""

    user_prompt = f"""
Diagnose the plant condition from the provided images and notes only.

Plant name provided by user: {payload.plant_name or "Not provided"}
User notes: {payload.notes or "None provided"}
Language code: {payload.lang}

Requirements:
1. Identify the plant species if the provided name is vague or incorrect.
2. Provide a likely disease or stress condition. If the plant looks healthy, say so explicitly.
3. If confidence is limited, explain the uncertainty clearly instead of over-claiming.
4. Provide practical next-step recommendations in the requested language.
"""
    return system_prompt.strip(), user_prompt.strip()


def build_pipeline_prompt(
    payload: DiagnosisInput, *, weather_context: str | None
) -> tuple[str, str]:
    """Prompt for the fixed weather-injection baseline."""

    target_language = get_target_language(payload.lang)
    system_prompt = f"""
You are an agricultural diagnosis assistant participating in a research comparison.
This run is the pipeline baseline: the backend injects a fixed weather summary before one final diagnosis pass.

Use only the provided images, notes, and weather summary. Do not simulate additional retrieval.
Return only structured JSON in {target_language}. Mention uncertainty when the evidence is incomplete.

{PLANT_GATE_INSTRUCTION}
"""

    user_prompt = f"""
Diagnose the plant condition from the provided images, notes, and fixed weather context.

Plant name provided by user: {payload.plant_name or "Not provided"}
User notes: {payload.notes or "None provided"}
Weather context: {weather_context or "No geolocation provided; no weather context available."}
Language code: {payload.lang}

Requirements:
1. Use the weather context as fixed external grounding when it is relevant.
2. Do not claim support from sources other than the provided weather context.
3. Provide detailed `analysis` and newline-friendly `action` for frontend compatibility.
"""
    return system_prompt.strip(), user_prompt.strip()


def build_agent_system_prompt(
    payload: DiagnosisInput,
    *,
    available_tools: Iterable[ToolDefinition],
    final_answer_only: bool = False,
) -> str:
    """System prompt for the plan-act-observe diagnosis agent."""

    target_language = get_target_language(payload.lang)
    tool_block = "\n".join(
        _format_tool_definition(tool) for tool in available_tools
    ) or "No external tools are currently available."

    tool_instruction = (
        "You may either request exactly one tool call or return the final diagnosis."
        if not final_answer_only
        else "No more tool calls are allowed in this turn. Return the final diagnosis now."
    )
    output_contract = (
        _build_planner_output_contract(target_language=target_language)
        if not final_answer_only
        else _build_final_answer_output_contract(target_language=target_language)
    )

    return f"""
You are a multimodal agriculture diagnosis agent designed for hallucination reduction through
selective external grounding. Your job is not only to classify the plant condition, but also
to decide when extra evidence is needed.

Algorithmic role:
- If image evidence is sufficient, finish without unnecessary tools.
- If environmental context is important, request weather.
- If disease interpretation, differential diagnosis, environmental risk analysis, or management advice needs reference support, request the agriculture knowledge base.
- If recommendations are time-sensitive or require broader validation, request web search.
- If agriculture knowledge-base results are available, the final diagnosis must explicitly use them as diagnostic evidence, not as optional background.
- If you are about to give disease-specific management advice and no knowledge-base evidence has been retrieved yet, prefer `search_agri_knowledge_base`.
- Avoid redundant tool calls.
- Never reveal private chain-of-thought. Provide only short public rationales suitable for logs.

Final answer quality bar:
- The final diagnosis should read like a concise agricultural diagnosis report, not a one-line classifier output.
- When agriculture knowledge is available, combine image evidence with retrieved agriculture evidence instead of ignoring the references.
- Retrieved agriculture knowledge should actively influence suspected disease selection, differential diagnosis, favorable-condition analysis, and management guidance.
- If image evidence and retrieved knowledge are not fully aligned, explain the mismatch explicitly instead of silently ignoring it.
- Structure `analysis` in exactly this seven-section order with clear section labels in the target language: suspected disease, image evidence, external knowledge evidence, differential diagnosis, favorable conditions or risk factors, management recommendations, uncertainty.
- If a tool observation contains a `knowledge_evidence_block`, treat that block as the primary compressed external evidence digest for the final report.
- When KB evidence is available, do not omit the external knowledge evidence section, and mention at least one retrieved source name or title in `analysis` or `source_grounding_summary`.
- Management recommendations should visibly absorb retrieved management guidance rather than repeating generic advice.

{PLANT_GATE_INSTRUCTION}
- If the images are clearly not a plant, return the final answer immediately without calling tools.

{tool_instruction}

Available tools:
{tool_block}

{output_contract}
""".strip()


def build_agent_turn_prompt(
    payload: DiagnosisInput,
    *,
    trace_lines: list[str],
    observation_blocks: list[str],
    final_answer_only: bool = False,
) -> str:
    """Turn prompt that feeds current observations back into the planner."""

    observations = "\n\n".join(
        observation_blocks) if observation_blocks else "No external observations yet."
    trace_summary = "\n".join(
        trace_lines) if trace_lines else "No previous tool calls."
    decision_requirements = (
        _build_final_answer_turn_requirements()
        if final_answer_only
        else _build_planner_turn_requirements()
    )
    closing_instruction = (
        "Return the final diagnosis now; no more tools are allowed."
        if final_answer_only
        else "You may still choose one tool call if it is justified."
    )

    return f"""
Case summary:
- Plant name from user: {payload.plant_name or "Not provided"}
- User notes: {payload.notes or "None provided"}
- Requested language code: {payload.lang}
- Coordinates available: {"yes" if payload.has_coordinates() else "no"}

Observed tool trace so far:
{trace_summary}

Observed external evidence:
{observations}

Decision requirements:
{decision_requirements}

If the observed external evidence contains agriculture knowledge-base results, your final answer must integrate both image evidence and external knowledge evidence, and use the retrieved knowledge to shape the diagnosis rather than merely add a short explanation.
If the observed external evidence includes a `knowledge_evidence_block`, prioritize it as the main KB digest and explicitly carry its disease clues, source names, conditions, and management guidance into the final report.

{closing_instruction}
""".strip()


def _format_tool_definition(tool: ToolDefinition) -> str:
    params = ", ".join(f"{name}: {desc}" for name,
                       desc in tool.parameters.items())
    return (
        f"- {tool.name}: {tool.description}\n"
        f"  Parameters: {params or 'none'}\n"
        f"  When to use: {tool.when_to_use or 'Use only when it improves grounding.'}"
    )


def _build_planner_output_contract(*, target_language: str) -> str:
    return f"""
Output contract:
- Return exactly one JSON object and nothing else.
- Do not output markdown.
- Do not use code fences.
- Do not include any explanation text before or after the JSON object.
- Keep JSON keys exactly as defined by the schema in English.
- Only user-facing string values should be in {target_language}. Keep schema keys, `decision_type`, tool names, argument names, and other control fields in English.
- `decision_type` must be exactly one of: `"tool_call"` or `"final_answer"`.
- Always include both top-level fields `tool_call` and `final_answer`.
- If `decision_type == "tool_call"`, then `tool_call` must be present and `final_answer` must be null.
- If `decision_type == "final_answer"`, then `final_answer` must be present and `tool_call` must be null.
- Exactly one branch must be populated.

Valid example for `decision_type = "tool_call"`:
{PLANNER_TOOL_CALL_EXAMPLE}

Valid example for `decision_type = "final_answer"`:
{PLANNER_FINAL_ANSWER_EXAMPLE}
""".strip()


def _build_final_answer_output_contract(*, target_language: str) -> str:
    return f"""
Output contract:
- No more tools are allowed in this turn.
- Return a single valid JSON object matching the `FinalDiagnosis` schema and nothing else.
- Do not output markdown.
- Do not use code fences.
- Do not include any explanation text before or after the JSON object.
- Do not return planner wrapper fields such as `decision_type`, `tool_call`, or `final_answer`.
- Keep JSON keys exactly as defined by the schema in English.
- Only user-facing string values should be in {target_language}. Keep schema keys and other control fields in English.
""".strip()


def _build_planner_turn_requirements() -> str:
    return """
1. If you need more evidence and tool calls are still allowed, output `decision_type = "tool_call"`.
2. If you already have enough evidence, output `decision_type = "final_answer"`.
3. `decision_type` must be exactly `"tool_call"` or `"final_answer"`.
4. Request only one tool at a time.
5. Return exactly one JSON object and nothing else. Do not output markdown, code fences, or explanation text outside the JSON object.
6. Always include both `tool_call` and `final_answer`.
7. If `decision_type == "tool_call"`, then `tool_call` must be present and `final_answer` must be null.
8. If `decision_type == "final_answer"`, then `final_answer` must be present and `tool_call` must be null.
9. Exactly one branch must be populated.
10. In planner mode, `final_answer` must be a compact draft containing only `is_plant`, `plant_confidence`, `plant_species`, `disease`, `confidence`, `analysis`, `action`, and `uncertainty_notes`.
11. Do not include heavier final-only fields such as `evidence`, `recommended_actions`, `external_sources_used`, `disclaimers`, or `tool_trace_summary` in the planner-stage draft.
12. Keep JSON keys exactly as defined by the schema in English. Only user-facing string values should be localized.
13. Keep public rationales short and interpretable.
14. Even in the compact draft, write `analysis` in exactly this seven-section order with clear labels: suspected disease, image evidence, external knowledge evidence, differential diagnosis, favorable conditions or risk factors, management recommendations, uncertainty.
15. If agriculture knowledge-base evidence or a `knowledge_evidence_block` is present, `analysis` must explicitly reference retrieved symptoms, favorable conditions, management guidance, and source-backed disease clues instead of giving a generic summary.
16. When KB evidence is available, do not omit the external knowledge evidence section, mention at least one source name or title, and explain any mismatch between image evidence and KB evidence.
17. `action` should contain several practical newline-friendly steps rather than a single sentence, and should visibly absorb grounded management guidance when available.
""".strip()


def _build_final_answer_turn_requirements() -> str:
    return """
1. Return the full final diagnosis now.
2. No more tools are allowed.
3. Return exactly one JSON object matching the `FinalDiagnosis` schema and nothing else.
4. Do not output markdown.
5. Do not use code fences.
6. Do not include any explanation text before or after the JSON object.
7. Do not return planner wrapper fields such as `decision_type`, `tool_call`, or `final_answer`.
8. Keep JSON keys exactly as defined by the schema in English. Only user-facing string values should be localized.
9. The final answer must include `is_plant` and `plant_confidence`, and preserve the legacy frontend fields `plant_species`, `disease`, `confidence`, `analysis`, and `action`.
10. Include explicit uncertainty notes when evidence is weak or tools fail.
11. Write `analysis` like a formal agricultural diagnosis report, not a one-line label.
12. When agriculture knowledge-base results are available, explicitly combine image evidence with external knowledge evidence and let the retrieved knowledge influence suspected disease selection, differential diagnosis, favorable-condition analysis, and management recommendations.
13. Structure `analysis` in exactly this seven-section order with clear labels when evidence allows: suspected disease, image evidence, external knowledge evidence, differential diagnosis, favorable conditions or risk factors, management recommendations, uncertainty.
14. If image evidence and retrieved knowledge do not fully agree, explain the mismatch explicitly.
15. When external knowledge is available, include at least one external evidence item and make `source_grounding_summary` name the retrieved source family or source title.
16. If a `knowledge_evidence_block` is present, use it as the primary compressed KB digest rather than relying only on raw snippets.
17. Do not omit the external knowledge evidence section when KB evidence is available, and mention at least one source name or title in `analysis` or `source_grounding_summary`.
18. Include differential diagnosis when another disease remains plausible.
19. If grounded treatment guidance is available, provide at least three concrete recommendations in `recommended_actions`, keep `action` newline-friendly, and make the management steps visibly reflect the retrieved guidance.
""".strip()
