import asyncio
import csv
import json
import tempfile
import unittest
from pathlib import Path

from core.agent.schemas import AgentTrace, DiagnosisMode, DiagnosisRunResult, FinalDiagnosis
from evaluation.build_manifest import build_rows, write_manifest
from evaluation.metrics import SampleResult, label_matches, macro_f1, summarize
from evaluation.run_eval import load_manifest, run_evaluation


class LabelMatchingTests(unittest.TestCase):
    def test_matches_label_words_inside_longer_prediction(self):
        self.assertTrue(label_matches("Tomato late blight (Phytophthora infestans)", "Late blight"))

    def test_does_not_confuse_early_and_late_blight(self):
        self.assertFalse(label_matches("Early blight", "Late blight"))

    def test_alias_can_match(self):
        self.assertTrue(label_matches("Leaf mould", "Leaf mold", ["mould"]))

    def test_healthy_label(self):
        self.assertTrue(label_matches("Healthy leaf, no disease detected", "Healthy"))
        self.assertFalse(label_matches("Powdery mildew", "Healthy"))

    def test_empty_prediction_never_matches(self):
        self.assertFalse(label_matches("", "Late blight"))


class MacroF1Tests(unittest.TestCase):
    def test_perfect_predictions(self):
        self.assertEqual(macro_f1([("a", "a"), ("b", "b")]), 1.0)

    def test_confusion_lowers_score(self):
        score = macro_f1([("a", "a"), ("a", "b"), ("b", "b")])
        self.assertAlmostEqual(score, (2 / 3 + 2 / 3) / 2)

    def test_empty_input(self):
        self.assertIsNone(macro_f1([]))


class SummaryTests(unittest.TestCase):
    def test_errors_and_non_plant_rows_are_counted_separately(self):
        rows = [
            SampleResult("1", "pipeline", "Late blight", True, "Late blight", True, True, 1000, 1),
            SampleResult("2", "pipeline", "Early blight", True, "Late blight", True, False, 3000, 1),
            SampleResult("3", "pipeline", "Not a plant", False, "", False, False, 500, 0),
            SampleResult("4", "pipeline", "Late blight", True, error="boom"),
        ]
        aliases = {"Late blight": [], "Early blight": []}
        (summary,) = summarize(rows, aliases)
        self.assertEqual(summary.samples, 4)
        self.assertEqual(summary.errors, 1)
        self.assertEqual(summary.accuracy, 0.5)
        self.assertEqual(summary.non_plant_rejection_rate, 1.0)
        self.assertEqual(summary.median_latency_ms, 1000)


class FakeOrchestrator:
    """Answers 'Late blight' for every image; fails once for a chosen sample."""

    def __init__(self, fail_sample: str | None = None):
        self.calls = []
        self.fail_sample = fail_sample

    async def run_diagnosis(self, payload):
        self.calls.append((Path(payload.image_paths[0]).name, payload.requested_mode))
        if self.fail_sample and self.fail_sample in payload.image_paths[0]:
            self.fail_sample = None
            raise RuntimeError("temporary model error")
        mode = DiagnosisMode(payload.requested_mode)
        return DiagnosisRunResult(
            final_diagnosis=FinalDiagnosis(disease="Late blight", mode_used=mode),
            agent_trace=AgentTrace(mode_used=mode, tool_calls_count=1, stop_condition="done"),
        )


class EndToEndTests(unittest.TestCase):
    def _make_dataset(self, root: Path) -> Path:
        for folder, count in (("Tomato leaf late blight", 2), ("Tomato Early blight leaf", 2)):
            (root / "images" / folder).mkdir(parents=True)
            for index in range(count):
                (root / "images" / folder / f"img{index}.jpg").write_bytes(b"x")
        manifest = root / "eval" / "manifest.csv"
        rows = build_rows(root / "images", manifest, per_class=5)
        write_manifest(rows, manifest)
        return manifest

    def test_manifest_uses_plantdoc_labels_and_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = self._make_dataset(Path(tmp))
            with manifest.open() as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual({row["label"] for row in rows}, {"Late blight", "Early blight"})
            self.assertTrue(all(row["image_path"].startswith("../images/") for row in rows))
            samples = load_manifest(manifest)
            self.assertTrue(all(Path(sample.image_path).exists() for sample in samples))

    def test_run_scores_modes_and_resumes_after_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = self._make_dataset(Path(tmp))
            samples = load_manifest(manifest)
            out_dir = Path(tmp) / "run"

            first = FakeOrchestrator(fail_sample="Early blight leaf/img0")
            asyncio.run(
                run_evaluation(samples, ["single_shot", "agent"], out_dir, orchestrator_factory=lambda: first)
            )
            self.assertEqual(len(first.calls), 8)

            # Second run only retries the failed call.
            second = FakeOrchestrator()
            results = asyncio.run(
                run_evaluation(samples, ["single_shot", "agent"], out_dir, orchestrator_factory=lambda: second)
            )
            self.assertEqual(len(second.calls), 1)
            self.assertEqual(len(results), 8)
            self.assertTrue(all(not row.error for row in results))

            summary = json.loads((out_dir / "summary.json").read_text())
            self.assertEqual([item["mode"] for item in summary], ["single_shot", "agent"])
            for item in summary:
                self.assertEqual(item["accuracy"], 0.5)
            self.assertIn("| agent |", (out_dir / "summary.md").read_text())


if __name__ == "__main__":
    unittest.main()
