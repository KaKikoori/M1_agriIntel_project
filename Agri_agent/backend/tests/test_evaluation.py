import asyncio
import csv
import json
import tempfile
import unittest
from pathlib import Path

from core.agent.schemas import AgentStep, AgentTrace, DiagnosisMode, DiagnosisRunResult, FinalDiagnosis, ToolResult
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


class FailureHandlingTests(unittest.TestCase):
    """Covers the failure modes seen in a real run: swallowed agent errors and API quotas."""

    def _samples(self, tmp: Path, count: int = 2):
        rows = []
        for index in range(count):
            image = tmp / f"img{index}.jpg"
            image.write_bytes(b"x")
            rows.append(f"s{index},{image.name},Tomato,Late blight,,1,,,")
        manifest = tmp / "manifest.csv"
        manifest.write_text(
            "sample_id,image_path,crop,label,aliases,is_plant,notes,lat,lng\n" + "\n".join(rows) + "\n"
        )
        return load_manifest(manifest)

    @staticmethod
    async def _no_sleep(_seconds):
        return None

    def test_agent_placeholder_answer_counts_as_error_with_reason(self):
        class FailingAgent:
            async def run_diagnosis(self, payload):
                trace = AgentTrace(
                    mode_used=DiagnosisMode.AGENT,
                    stop_condition="final_answer_generation_failed",
                    steps=[
                        AgentStep(
                            step_index=1,
                            tool_result=ToolResult(tool_name="planner", status="failed", error="400 INVALID_ARGUMENT"),
                        )
                    ],
                )
                return DiagnosisRunResult(
                    final_diagnosis=FinalDiagnosis(disease="Unable to diagnose", mode_used=DiagnosisMode.AGENT),
                    agent_trace=trace,
                )

        with tempfile.TemporaryDirectory() as tmp:
            samples = self._samples(Path(tmp), 1)
            results = asyncio.run(
                run_evaluation(samples, ["agent"], Path(tmp) / "run", orchestrator_factory=FailingAgent)
            )
            self.assertEqual(len(results), 1)
            self.assertIn("final_answer_generation_failed", results[0].error)
            self.assertIn("400 INVALID_ARGUMENT", results[0].error)
            summary = (Path(tmp) / "run" / "summary.md").read_text()
            self.assertIn("| agent | agent_failed | 1 |", summary)

    def test_rate_limit_is_retried_after_waiting(self):
        class FlakyQuota(FakeOrchestrator):
            def __init__(self):
                super().__init__()
                self.failures_left = 2

            async def run_diagnosis(self, payload):
                if self.failures_left:
                    self.failures_left -= 1
                    raise RuntimeError("429 RESOURCE_EXHAUSTED: requests per minute")
                return await super().run_diagnosis(payload)

        waits = []

        async def record_sleep(seconds):
            waits.append(seconds)

        with tempfile.TemporaryDirectory() as tmp:
            samples = self._samples(Path(tmp), 1)
            orchestrator = FlakyQuota()
            results = asyncio.run(
                run_evaluation(
                    samples,
                    ["single_shot"],
                    Path(tmp) / "run",
                    orchestrator_factory=lambda: orchestrator,
                    rate_limit_wait_seconds=10,
                    sleep=record_sleep,
                )
            )
            self.assertEqual(results[0].error, "")
            self.assertEqual(waits, [10, 20])

    def test_daily_quota_stops_the_run_and_keeps_progress(self):
        class DailyQuota(FakeOrchestrator):
            async def run_diagnosis(self, payload):
                if len(self.calls) >= 2:
                    self.calls.append(None)
                    raise RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel")
                return await super().run_diagnosis(payload)

        with tempfile.TemporaryDirectory() as tmp:
            samples = self._samples(Path(tmp), 3)
            orchestrator = DailyQuota()
            results = asyncio.run(
                run_evaluation(
                    samples,
                    ["single_shot", "agent"],
                    Path(tmp) / "run",
                    orchestrator_factory=lambda: orchestrator,
                    sleep=self._no_sleep,
                )
            )
            # Sample s0 ran in both modes (interleaved), then the quota stopped the run.
            ok = [(row.sample_id, row.mode) for row in results if not row.error]
            self.assertEqual(ok, [("s0", "single_shot"), ("s0", "agent")])
            self.assertEqual(len(orchestrator.calls), 3)

    def test_report_only_flags_old_agent_rows_without_calling_the_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            samples = self._samples(Path(tmp), 1)
            out_dir = Path(tmp) / "run"
            out_dir.mkdir()
            old_row = SampleResult("s0", "agent", "Late blight", True, "Unable to diagnose")
            old_row.stop_condition = "planner_call_failed"
            (out_dir / "results.jsonl").write_text(json.dumps(old_row.to_dict()) + "\n")

            def no_api():
                raise AssertionError("report-only must not create an orchestrator")

            asyncio.run(run_evaluation(samples, ["agent"], out_dir, orchestrator_factory=no_api, report_only=True))
            summary = (out_dir / "summary.md").read_text()
            self.assertIn("| agent | 1 | 1 |", summary)
            self.assertIn("agent_failed", summary)
