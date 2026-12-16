import json
import unittest
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from core.agent.schemas import DiagnosisMode, FinalAnswerDraft, FinalDiagnosis, PlannerDecision, ToolCall
from core.agent.tools import DEFAULT_KB_DIR, GroundingToolbox
from core.knowledge_base.adapters import parse_knowledge_records
from core.knowledge_base.indexer import normalize_open_agri_record
from database.models import Diagnosis
from routers.diagnose import looks_like_instruction, normalize_action, normalize_tool_trace_summary


class ToolingTests(unittest.IsolatedAsyncioTestCase):
    async def test_kb_search_returns_seeded_passages(self):
        toolbox = GroundingToolbox(kb_dir=str(DEFAULT_KB_DIR))
        result = await toolbox.search_agri_knowledge_base(
            query="tomato late blight rainfall", top_k=2
        )
        self.assertEqual(result.status, "success")
        self.assertGreaterEqual(len(result.output["results"]), 1)
        self.assertIn("tomato", result.output["results"][0]["title"].lower())
        self.assertIn("evidence_summary", result.output["results"][0])
        self.assertIn("management_summary", result.output["results"][0])
        self.assertIn("matched_symptoms", result.output["results"][0])
        self.assertIn("source_url", result.output["results"][0])
        self.assertIn("crop", result.output["results"][0])
        self.assertIn("knowledge_summary", result.output["results"][0])
        self.assertIn("diagnostic_evidence", result.output["results"][0])
        self.assertIn("evidence_card", result.output["results"][0])
        self.assertIn("result_highlights", result.output)
        self.assertIn("top_sources", result.output)
        self.assertIn("knowledge_evidence_items", result.output)
        self.assertIn("knowledge_evidence_block", result.output)
        self.assertIn("Disease:", result.output["knowledge_evidence_block"])
        self.assertIn("Source:", result.output["knowledge_evidence_block"])
        self.assertIn("Evidence:", result.summary)
        self.assertIn("source=", result.summary)
        first_evidence_item = result.output["knowledge_evidence_items"][0]
        self.assertIn("disease", first_evidence_item)
        self.assertIn("source", first_evidence_item)
        self.assertIn("management", first_evidence_item)
        self.assertIn("similarity_score", first_evidence_item)

    async def test_web_search_stub_is_truthfully_unavailable(self):
        toolbox = GroundingToolbox(web_search_provider="stub")
        result = await toolbox.search_web_agriculture(query="tomato fungicide label", top_k=2)
        self.assertEqual(result.status, "unavailable")
        self.assertEqual(result.output["results"], [])

    @patch("core.agent.tools.httpx.AsyncClient")
    async def test_weather_tool_normalizes_success_response(self, mock_client_cls):
        mock_response = Mock()
        mock_response.raise_for_status.return_value = None
        mock_response.json.return_value = {
            "daily": {
                "temperature_2m_mean": [20.0, 22.0, 24.0],
                "rain_sum": [1.0, 0.0, 3.0],
            }
        }
        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response
        mock_client.__aenter__.return_value = mock_client
        mock_client_cls.return_value = mock_client

        toolbox = GroundingToolbox()
        result = await toolbox.get_weather_history(lat=10.0, lon=20.0)
        self.assertEqual(result.status, "success")
        self.assertIn("average 22.0", result.summary)
        self.assertEqual(result.output["total_rainfall_mm"], 4.0)

    async def test_execute_tool_reads_structured_weather_arguments(self):
        toolbox = GroundingToolbox()
        toolbox.get_weather_history = AsyncMock(
            return_value=Mock(tool_name="get_weather_history", status="success")
        )

        await toolbox.execute_tool(
            ToolCall(
                tool_name="get_weather_history",
                arguments={"lat": 12.3, "lon": 45.6},
            ),
            payload=Mock(lat=None, lng=None),
        )

        toolbox.get_weather_history.assert_awaited_once_with(lat=12.3, lon=45.6)

    async def test_execute_tool_reads_structured_web_arguments(self):
        toolbox = GroundingToolbox()
        toolbox.search_web_agriculture = AsyncMock(
            return_value=Mock(tool_name="search_web_agriculture", status="unavailable")
        )

        await toolbox.execute_tool(
            ToolCall(
                tool_name="search_web_agriculture",
                arguments={"query": "tomato fungicide label", "top_k": 2},
            ),
            payload=Mock(),
        )

        toolbox.search_web_agriculture.assert_awaited_once_with(
            query="tomato fungicide label",
            top_k=2,
        )

    async def test_execute_tool_reads_structured_kb_arguments(self):
        toolbox = GroundingToolbox()
        toolbox.search_agri_knowledge_base = AsyncMock(
            return_value=Mock(tool_name="search_agri_knowledge_base", status="success")
        )

        await toolbox.execute_tool(
            ToolCall(
                tool_name="search_agri_knowledge_base",
                arguments={"query": "tomato late blight", "top_k": 4},
            ),
            payload=Mock(),
        )

        toolbox.search_agri_knowledge_base.assert_awaited_once_with(
            query="tomato late blight",
            top_k=4,
        )

    async def test_execute_tool_uses_kb_default_top_k_when_unspecified(self):
        toolbox = GroundingToolbox()
        toolbox.default_top_k = 5
        toolbox.search_agri_knowledge_base = AsyncMock(
            return_value=Mock(tool_name="search_agri_knowledge_base", status="success")
        )

        await toolbox.execute_tool(
            ToolCall(
                tool_name="search_agri_knowledge_base",
                arguments={"query": "grape black rot"},
            ),
            payload=Mock(),
        )

        toolbox.search_agri_knowledge_base.assert_awaited_once_with(
            query="grape black rot",
            top_k=5,
        )

    def test_plantwiseplus_json_auto_detection_keeps_body_text_and_pathogen_fields(self):
        records = parse_knowledge_records(
            Path("data/plantwiseplus/json/grape_diseases.json")
        )

        self.assertTrue(records)
        normalized = normalize_open_agri_record(records[0])

        self.assertEqual(normalized.source_family, "plantwiseplus")
        self.assertIn("yellowish spots", normalized.raw_text.lower())
        self.assertIn("plasmopara viticola", normalized.causes_pathogen.lower())


class SchemaNormalizationTests(unittest.TestCase):
    def test_final_diagnosis_normalization_backfills_legacy_fields(self):
        diagnosis = FinalDiagnosis(
            plant_species="Tomato",
            disease="Late blight",
            confidence="88%",
            recommended_actions=["Remove infected leaves", "Improve airflow"],
            reasoning_summary="Weather and lesion pattern support a late blight hypothesis.",
            language="en",
        )
        normalized = diagnosis.normalized(
            mode_used=DiagnosisMode.AGENT,
            weather_context_used="Past 7 days weather: average 18°C, total rainfall 20mm.",
            tool_trace_summary=["Step 1: get_weather_history [success] - retrieved weather summary"],
        )
        self.assertEqual(normalized.disease_name, "Late blight")
        self.assertIn("Remove infected leaves", normalized.action)
        self.assertEqual(normalized.mode_used, DiagnosisMode.AGENT)
        self.assertTrue(normalized.source_grounding_summary)

    def test_diagnosis_model_includes_research_columns(self):
        column_names = {column.name for column in Diagnosis.__table__.columns}
        self.assertIn("mode_used", column_names)
        self.assertIn("uncertainty_notes", column_names)
        self.assertIn("source_grounding_summary", column_names)
        self.assertIn("tool_trace_summary", column_names)
        self.assertIn("external_sources_used", column_names)
        self.assertIn("agent_trace", column_names)

    def test_final_answer_draft_upgrades_to_final_diagnosis(self):
        draft = FinalAnswerDraft(
            plant_species="Tomato",
            disease="Powdery mildew",
            confidence="81%",
            analysis="Leaf surface powdering is visually consistent with powdery mildew.",
            action="1. Remove heavily affected leaves.",
            uncertainty_notes="Image quality limits certainty.",
        )

        final_diagnosis = draft.to_final_diagnosis(language="en")

        self.assertIsInstance(final_diagnosis, FinalDiagnosis)
        self.assertEqual(final_diagnosis.disease, "Powdery mildew")
        self.assertEqual(final_diagnosis.language, "en")

    def test_planner_decision_rejects_invalid_decision_type(self):
        with self.assertRaises(ValidationError):
            PlannerDecision(decision_type="unsupported", public_rationale="bad")

    def test_planner_decision_requires_tool_call_branch(self):
        with self.assertRaises(ValidationError):
            PlannerDecision(decision_type="tool_call", public_rationale="Need evidence.")

        with self.assertRaises(ValidationError):
            PlannerDecision(
                decision_type="tool_call",
                public_rationale="Need evidence.",
                tool_call=ToolCall(tool_name="search_agri_knowledge_base"),
                final_answer=FinalAnswerDraft(disease="Late blight"),
            )

    def test_planner_decision_requires_final_answer_branch(self):
        with self.assertRaises(ValidationError):
            PlannerDecision(decision_type="final_answer", public_rationale="Enough evidence.")

        with self.assertRaises(ValidationError):
            PlannerDecision(
                decision_type="final_answer",
                public_rationale="Enough evidence.",
                tool_call=ToolCall(tool_name="search_agri_knowledge_base"),
                final_answer=FinalAnswerDraft(disease="Late blight"),
            )

    def test_planner_schema_avoids_additional_properties(self):
        schema_json = json.dumps(PlannerDecision.model_json_schema(), ensure_ascii=False)
        self.assertNotIn("additionalProperties", schema_json)

        tool_call = ToolCall(
            tool_name="search_agri_knowledge_base",
            arguments={"query": "tomato late blight", "top_k": 3},
        )

        self.assertEqual(
            tool_call.arguments.to_payload(),
            {"query": "tomato late blight", "top_k": 3},
        )

    def test_looks_like_instruction_filters_prompt_style_action_text(self):
        self.assertTrue(
            looks_like_instruction("Provide diagnosis and recommended actions for powdery mildew.")
        )
        self.assertTrue(looks_like_instruction("Generate treatment plan for tomato blight."))
        self.assertFalse(looks_like_instruction("Apply copper fungicide according to the product label."))

    def test_normalize_action_rejects_instruction_and_uses_recommended_actions(self):
        payload = {
            "action": "Provide diagnosis and recommended actions for powdery mildew on tomato.",
            "recommended_actions": [
                "Remove heavily infected leaves.",
                {"description": "Improve airflow around the canopy."},
            ],
        }

        normalized = normalize_action(payload)

        self.assertNotIn("Provide diagnosis", normalized)
        self.assertIn("1. Remove heavily infected leaves.", normalized)
        self.assertIn("2. Improve airflow around the canopy.", normalized)

    def test_normalize_action_uses_alternative_treatment_field_when_needed(self):
        payload = {
            "action": "",
            "recommended_actions": [],
            "treatment_plan": "1. Isolate affected plants.\n2. Avoid overhead watering.",
        }

        self.assertEqual(
            normalize_action(payload),
            "1. Isolate affected plants.\n2. Avoid overhead watering.",
        )

    def test_normalize_tool_trace_summary_handles_lists_and_strings(self):
        self.assertEqual(
            normalize_tool_trace_summary(["Step 1: weather", "", "Step 2: KB"]),
            "Step 1: weather\nStep 2: KB",
        )
        self.assertEqual(
            normalize_tool_trace_summary("Step 1: weather\nStep 2: KB"),
            "Step 1: weather\nStep 2: KB",
        )
        self.assertEqual(normalize_tool_trace_summary({"summary": "ignored"}), "")


if __name__ == "__main__":
    unittest.main()
