import os
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from core.agent.prompts import build_agent_system_prompt, build_pipeline_prompt, build_single_shot_prompt
from core.agent.schemas import DiagnosisInput, DiagnosisMode, FinalAnswerDraft, FinalDiagnosis
from routers.diagnose import remove_uploaded_files, should_reject_as_non_plant


class PlantGateSchemaTests(unittest.TestCase):
    def test_defaults_keep_existing_outputs_valid(self):
        diagnosis = FinalDiagnosis(plant_species="Tomato", disease="Late blight")
        self.assertTrue(diagnosis.is_plant)
        self.assertEqual(diagnosis.plant_confidence, 1.0)

    def test_plant_confidence_must_be_between_zero_and_one(self):
        with self.assertRaises(ValidationError):
            FinalDiagnosis(plant_confidence=1.5)
        with self.assertRaises(ValidationError):
            FinalAnswerDraft(plant_confidence=-0.1)

    def test_draft_carries_gate_fields_into_final_diagnosis(self):
        draft = FinalAnswerDraft(is_plant=False, plant_confidence=0.05)
        final = draft.to_final_diagnosis(language="en")
        self.assertFalse(final.is_plant)
        self.assertEqual(final.plant_confidence, 0.05)

    def test_normalized_preserves_gate_fields(self):
        diagnosis = FinalDiagnosis(is_plant=False, plant_confidence=0.1).normalized(
            mode_used=DiagnosisMode.PIPELINE
        )
        self.assertFalse(diagnosis.is_plant)
        self.assertEqual(diagnosis.plant_confidence, 0.1)


class PlantGatePromptTests(unittest.TestCase):
    def setUp(self):
        self.payload = DiagnosisInput(image_paths=["leaf.jpg"], lang="en")

    def test_all_modes_ask_for_gate_fields(self):
        prompts = [
            build_single_shot_prompt(self.payload)[0],
            build_pipeline_prompt(self.payload, weather_context=None)[0],
            build_agent_system_prompt(self.payload, available_tools=[]),
            build_agent_system_prompt(self.payload, available_tools=[], final_answer_only=True),
        ]
        for prompt in prompts:
            self.assertIn("is_plant", prompt)
            self.assertIn("plant_confidence", prompt)


class RejectionRuleTests(unittest.TestCase):
    def test_rejects_when_model_says_not_a_plant(self):
        self.assertTrue(should_reject_as_non_plant({"is_plant": False, "plant_confidence": 0.9}))

    def test_rejects_when_confidence_below_threshold(self):
        self.assertTrue(
            should_reject_as_non_plant({"is_plant": True, "plant_confidence": 0.3}, threshold=0.5)
        )

    def test_accepts_confident_plant(self):
        self.assertFalse(
            should_reject_as_non_plant(
                {"is_plant": True, "plant_confidence": 0.95, "confidence": "100%"}, threshold=0.5
            )
        )

    def test_high_percentage_confidence_is_not_mistaken_for_zero(self):
        # The old rule matched "0%" as a substring, so "100%" or "80%" was rejected by mistake.
        for confidence in ("100%", "80%", "10%"):
            self.assertFalse(should_reject_as_non_plant({"confidence": confidence}, threshold=0.5))

    def test_legacy_text_markers_still_reject(self):
        self.assertTrue(should_reject_as_non_plant({"plant_species": "无法识别"}, threshold=0.5))
        self.assertTrue(should_reject_as_non_plant({"disease": "无法诊断"}, threshold=0.5))

    def test_threshold_can_come_from_environment(self):
        previous = os.environ.get("PLANT_CONFIDENCE_THRESHOLD")
        os.environ["PLANT_CONFIDENCE_THRESHOLD"] = "0.8"
        try:
            self.assertTrue(should_reject_as_non_plant({"is_plant": True, "plant_confidence": 0.7}))
        finally:
            if previous is None:
                os.environ.pop("PLANT_CONFIDENCE_THRESHOLD", None)
            else:
                os.environ["PLANT_CONFIDENCE_THRESHOLD"] = previous


class UploadCleanupTests(unittest.TestCase):
    def test_remove_uploaded_files_deletes_rejected_images(self):
        # Stored paths look like "/uploads/<name>" and are relative to the backend folder.
        previous_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                Path("uploads").mkdir()
                image = Path("uploads") / "rejected.jpg"
                image.write_bytes(b"fake")
                remove_uploaded_files(["/uploads/rejected.jpg"])
                self.assertFalse(image.exists())
            finally:
                os.chdir(previous_cwd)

    def test_remove_uploaded_files_ignores_missing_files(self):
        remove_uploaded_files(["/does/not/exist.jpg"])


if __name__ == "__main__":
    unittest.main()
