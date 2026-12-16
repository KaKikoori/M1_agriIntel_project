import os
import unittest

from core.agent.orchestrator import resolve_diagnosis_mode
from core.agent.prompts import (
    build_agent_system_prompt,
    build_agent_turn_prompt,
    build_pipeline_prompt,
    build_single_shot_prompt,
)
from core.agent.schemas import DiagnosisInput, DiagnosisMode, ToolDefinition


class DiagnosisModeTests(unittest.TestCase):
    def test_resolve_diagnosis_mode_prefers_request_override(self):
        os.environ["DIAGNOSIS_MODE"] = "pipeline"
        self.assertEqual(resolve_diagnosis_mode("agent"), DiagnosisMode.AGENT)

    def test_resolve_diagnosis_mode_uses_environment_default(self):
        os.environ["DIAGNOSIS_MODE"] = "single_shot"
        self.assertEqual(resolve_diagnosis_mode(None), DiagnosisMode.SINGLE_SHOT)

    def test_invalid_mode_raises_value_error(self):
        with self.assertRaises(ValueError):
            resolve_diagnosis_mode("unsupported")


class PromptBuilderTests(unittest.TestCase):
    def test_agent_planner_prompts_enforce_strict_json_contract(self):
        payload = DiagnosisInput(
            image_paths=["uploads/example.jpg"],
            notes="White powdery patches on leaves",
            lang="fr",
            plant_name="Tomato",
        )
        tools = [
            ToolDefinition(
                name="search_agri_knowledge_base",
                description="Search curated agriculture references.",
                parameters={"query": "Short agronomy query", "top_k": "Optional result count"},
                when_to_use="Use when treatment advice needs grounded references.",
            )
        ]

        system_prompt = build_agent_system_prompt(
            payload, available_tools=tools, final_answer_only=False
        )
        user_prompt = build_agent_turn_prompt(
            payload,
            trace_lines=["Step 1: search_agri_knowledge_base [success] - Retrieved reference."],
            observation_blocks=["Tool returned one powdery mildew reference."],
            final_answer_only=False,
        )

        self.assertIn("Return exactly one JSON object and nothing else.", system_prompt)
        self.assertIn("Do not output markdown.", system_prompt)
        self.assertIn("Do not use code fences.", system_prompt)
        self.assertIn("Do not include any explanation text before or after the JSON object.", system_prompt)
        self.assertIn('`decision_type` must be exactly one of: `"tool_call"` or `"final_answer"`.', system_prompt)
        self.assertIn("Always include both top-level fields `tool_call` and `final_answer`.", system_prompt)
        self.assertIn('If `decision_type == "tool_call"`, then `tool_call` must be present and `final_answer` must be null.', system_prompt)
        self.assertIn('If `decision_type == "final_answer"`, then `final_answer` must be present and `tool_call` must be null.', system_prompt)
        self.assertIn("Exactly one branch must be populated.", system_prompt)
        self.assertIn('"decision_type": "tool_call"', system_prompt)
        self.assertIn('"tool_name": "search_agri_knowledge_base"', system_prompt)
        self.assertIn('"query": "tomato powdery mildew treatment"', system_prompt)
        self.assertIn('"top_k": 5', system_prompt)
        self.assertIn('"decision_type": "final_answer"', system_prompt)
        self.assertIn('"plant_species": "Grape"', system_prompt)
        self.assertIn("The final diagnosis should read like a concise agricultural diagnosis report", system_prompt)
        self.assertIn("the final diagnosis must explicitly use them", system_prompt)
        self.assertIn("diagnostic evidence, not as optional background", system_prompt)
        self.assertIn("image evidence, external knowledge evidence, differential diagnosis", system_prompt)
        self.assertIn("exactly this seven-section order", system_prompt)
        self.assertIn("knowledge_evidence_block", system_prompt)
        self.assertIn("at least one retrieved source name or title", system_prompt)
        self.assertIn("Management recommendations should visibly absorb retrieved management guidance", system_prompt)
        self.assertIn(r'"action": "1. Remove heavily infected leaves and fallen debris.\n2. Improve canopy airflow and reduce long leaf-wetness periods.\n3. If disease pressure stays high, follow a locally approved fungicide program.\n4. Re-check new leaves within 5 to 7 days."', system_prompt)
        self.assertIn("Only user-facing string values should be in French.", system_prompt)

        self.assertIn('`decision_type` must be exactly `"tool_call"` or `"final_answer"`.', user_prompt)
        self.assertIn("Return exactly one JSON object and nothing else. Do not output markdown, code fences, or explanation text outside the JSON object.", user_prompt)
        self.assertIn("Always include both `tool_call` and `final_answer`.", user_prompt)
        self.assertIn("Exactly one branch must be populated.", user_prompt)
        self.assertIn("`final_answer` must be a compact draft containing only `is_plant`, `plant_confidence`, `plant_species`, `disease`, `confidence`, `analysis`, `action`, and `uncertainty_notes`.", user_prompt)
        self.assertIn("Keep JSON keys exactly as defined by the schema in English. Only user-facing string values should be localized.", user_prompt)
        self.assertIn("must integrate both image evidence and external knowledge evidence", user_prompt)
        self.assertIn("shape the diagnosis rather than merely add a short explanation", user_prompt)
        self.assertIn("knowledge_evidence_block", user_prompt)
        self.assertIn("prioritize it as the main KB digest", user_prompt)
        self.assertIn("source names, conditions, and management guidance", user_prompt)
        self.assertIn("differential diagnosis", user_prompt.lower())

    def test_agent_final_answer_only_prompts_forbid_planner_wrapper_fields(self):
        payload = DiagnosisInput(
            image_paths=["uploads/example.jpg"],
            notes="Dark lesions after rain",
            lang="en",
            plant_name="Tomato",
        )

        system_prompt = build_agent_system_prompt(
            payload, available_tools=[], final_answer_only=True
        )
        user_prompt = build_agent_turn_prompt(
            payload,
            trace_lines=["Step 1: get_weather_history [success] - Past 7 days weather: average 20.0°C."],
            observation_blocks=["Weather stayed cool and wet during symptom onset."],
            final_answer_only=True,
        )

        self.assertIn("No more tools are allowed in this turn.", system_prompt)
        self.assertIn("Return a single valid JSON object matching the `FinalDiagnosis` schema and nothing else.", system_prompt)
        self.assertIn("Do not output markdown.", system_prompt)
        self.assertIn("Do not use code fences.", system_prompt)
        self.assertIn("Do not include any explanation text before or after the JSON object.", system_prompt)
        self.assertIn("Do not return planner wrapper fields such as `decision_type`, `tool_call`, or `final_answer`.", system_prompt)
        self.assertIn("Keep JSON keys exactly as defined by the schema in English.", system_prompt)

        self.assertIn("No more tools are allowed.", user_prompt)
        self.assertIn("Return exactly one JSON object matching the `FinalDiagnosis` schema and nothing else.", user_prompt)
        self.assertIn("Do not output markdown.", user_prompt)
        self.assertIn("Do not use code fences.", user_prompt)
        self.assertIn("Do not include any explanation text before or after the JSON object.", user_prompt)
        self.assertIn("Do not return planner wrapper fields such as `decision_type`, `tool_call`, or `final_answer`.", user_prompt)
        self.assertIn("formal agricultural diagnosis report", user_prompt)
        self.assertIn("source_grounding_summary", user_prompt)
        self.assertIn("suspected disease, image evidence, external knowledge evidence", user_prompt)
        self.assertIn("If image evidence and retrieved knowledge do not fully agree", user_prompt)
        self.assertIn("If a `knowledge_evidence_block` is present", user_prompt)
        self.assertIn("Do not omit the external knowledge evidence section", user_prompt)
        self.assertIn("make the management steps visibly reflect the retrieved guidance", user_prompt)

    def test_single_shot_prompt_mentions_no_external_tools(self):
        payload = DiagnosisInput(
            image_paths=["uploads/example.jpg"],
            notes="Brown lesions",
            lang="en",
            plant_name="Tomato",
        )
        system_prompt, user_prompt = build_single_shot_prompt(payload)
        self.assertIn("single_shot baseline", system_prompt)
        self.assertIn("do not use external tools", system_prompt)
        self.assertIn("Brown lesions", user_prompt)

    def test_pipeline_prompt_includes_weather_context(self):
        payload = DiagnosisInput(
            image_paths=["uploads/example.jpg"],
            notes="Leaves are yellowing",
            lang="en",
            plant_name="Rice",
        )
        system_prompt, user_prompt = build_pipeline_prompt(
            payload, weather_context="Past 7 days weather: average 22.0°C, total rainfall 12.0mm."
        )
        self.assertIn("pipeline baseline", system_prompt)
        self.assertIn("Weather context", user_prompt)
        self.assertIn("22.0°C", user_prompt)


if __name__ == "__main__":
    unittest.main()
