import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.agent.llm_client import GeminiLLMClient
from core.agent.schemas import FinalDiagnosis


def _parsed_final_diagnosis() -> FinalDiagnosis:
    return FinalDiagnosis(
        plant_species="Tomato",
        disease="Late blight",
        confidence="86%",
        analysis="Structured diagnosis after retry.",
        action="1. Remove infected leaves.",
        reasoning_summary="Retry succeeded and the structured response parsed correctly.",
        language="en",
    )


class GeminiLLMClientTests(unittest.IsolatedAsyncioTestCase):
    @patch("core.agent.llm_client.genai.Client")
    async def test_retries_transient_503_without_reuploading_files(self, mock_client_cls):
        mock_client = Mock()
        mock_client.files.upload.return_value = SimpleNamespace(name="upload-1")
        mock_client.files.delete.return_value = None
        mock_client.models.generate_content.side_effect = [
            RuntimeError(
                "503 UNAVAILABLE. {'error': {'code': 503, 'message': 'high demand', 'status': 'UNAVAILABLE'}}"
            ),
            SimpleNamespace(parsed=_parsed_final_diagnosis(), text=""),
        ]
        mock_client_cls.return_value = mock_client

        client = GeminiLLMClient(
            api_key="test-key",
            model_name="gemini-2.5-flash",
            max_retries=2,
            retry_base_delay_seconds=0.0,
        )

        result = await client.generate_structured_output(
            system_instruction="Return JSON.",
            user_prompt="Diagnose this plant.",
            image_paths=["uploads/test.jpg"],
            response_schema=FinalDiagnosis,
        )

        self.assertEqual(result.disease, "Late blight")
        self.assertEqual(mock_client.files.upload.call_count, 1)
        self.assertEqual(mock_client.models.generate_content.call_count, 2)
        mock_client.files.delete.assert_called_once_with(name="upload-1")

    @patch("core.agent.llm_client.genai.Client")
    async def test_does_not_retry_non_retryable_schema_error(self, mock_client_cls):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = RuntimeError(
            "additionalProperties is not supported in the Gemini API."
        )
        mock_client_cls.return_value = mock_client

        client = GeminiLLMClient(
            api_key="test-key",
            model_name="gemini-2.5-flash",
            max_retries=2,
            retry_base_delay_seconds=0.0,
        )

        with self.assertRaisesRegex(
            RuntimeError, "additionalProperties is not supported in the Gemini API."
        ):
            await client.generate_structured_output(
                system_instruction="Return JSON.",
                user_prompt="Diagnose this plant.",
                image_paths=[],
                response_schema=FinalDiagnosis,
            )

        self.assertEqual(mock_client.models.generate_content.call_count, 1)

    @patch("core.agent.llm_client.genai.Client")
    async def test_raises_after_retry_budget_is_exhausted(self, mock_client_cls):
        mock_client = Mock()
        mock_client.models.generate_content.side_effect = [
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("503 UNAVAILABLE"),
        ]
        mock_client_cls.return_value = mock_client

        client = GeminiLLMClient(
            api_key="test-key",
            model_name="gemini-2.5-flash",
            max_retries=2,
            retry_base_delay_seconds=0.0,
        )

        with self.assertRaisesRegex(RuntimeError, "503 UNAVAILABLE"):
            await client.generate_structured_output(
                system_instruction="Return JSON.",
                user_prompt="Diagnose this plant.",
                image_paths=[],
                response_schema=FinalDiagnosis,
            )

        self.assertEqual(mock_client.models.generate_content.call_count, 3)


if __name__ == "__main__":
    unittest.main()
