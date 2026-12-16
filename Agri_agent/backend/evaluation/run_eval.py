"""Compare single_shot, pipeline and agent modes on a labeled image set.

Usage (from the backend folder):

    python -m evaluation.run_eval --manifest data/eval/manifest.csv --out eval_runs/first_run

The manifest is a CSV with columns:
    sample_id, image_path, crop, label, aliases, is_plant, notes, lat, lng
`image_path` is relative to the manifest file. `aliases` is an optional
"|"-separated list of other names for the label. `is_plant` is 1 or 0.

Results are appended to <out>/results.jsonl after every call, so an interrupted
run resumes where it stopped. The summary is written to <out>/summary.md and
<out>/summary.json.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from evaluation.metrics import SampleResult, format_markdown_table, label_matches, summarize

ALL_MODES = ("single_shot", "pipeline", "agent")

# Agent runs that ended in one of these states returned a placeholder answer
# (or skipped the planner), so they are counted as errors and retried.
AGENT_FAILURE_STOPS = {
    "planner_call_failed",
    "final_answer_generation_failed",
    "malformed_planner_decision",
}
RATE_LIMIT_MARKERS = ("429", "RESOURCE_EXHAUSTED", "rate limit", "quota")
DAILY_QUOTA_MARKERS = ("PerDay", "per day", "per_day", "daily")


class DailyQuotaExhausted(RuntimeError):
    """Raised to stop the run when the API daily quota is used up."""


def classify_error(error: str) -> str:
    if not error:
        return ""
    if any(marker in error for marker in RATE_LIMIT_MARKERS):
        if any(marker.lower() in error.lower() for marker in DAILY_QUOTA_MARKERS):
            return "daily_quota"
        return "rate_limit"
    if error.startswith("agent_failed"):
        return "agent_failed"
    return "other"


@dataclass
class Sample:
    sample_id: str
    image_path: str
    crop: str
    label: str
    aliases: list[str]
    is_plant: bool
    notes: str = ""
    lat: float | None = None
    lng: float | None = None


def load_manifest(path: Path) -> list[Sample]:
    samples = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            image_path = (path.parent / row["image_path"]).resolve()
            samples.append(
                Sample(
                    sample_id=row.get("sample_id") or image_path.stem,
                    image_path=str(image_path),
                    crop=(row.get("crop") or "").strip(),
                    label=(row.get("label") or "").strip(),
                    aliases=[alias.strip() for alias in (row.get("aliases") or "").split("|") if alias.strip()],
                    is_plant=(row.get("is_plant") or "1").strip().lower() in {"1", "true", "yes"},
                    notes=(row.get("notes") or "").strip(),
                    lat=_optional_float(row.get("lat")),
                    lng=_optional_float(row.get("lng")),
                )
            )
    return samples


def load_existing_results(path: Path) -> list[SampleResult]:
    if not path.exists():
        return []
    results = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = SampleResult.from_dict(json.loads(line))
            if row.stop_condition in AGENT_FAILURE_STOPS and not row.error:
                # Rows saved before failed agent runs were detected.
                row.error = f"agent_failed:{row.stop_condition}: recorded before error details were saved"
                row.correct = False
            results.append(row)
    return results


async def evaluate_sample(
    orchestrator: Any,
    sample: Sample,
    mode: str,
    *,
    give_crop_name: bool,
) -> SampleResult:
    from core.agent.schemas import DiagnosisInput

    payload = DiagnosisInput(
        image_paths=[sample.image_path],
        notes=sample.notes,
        lang="en",
        plant_name=sample.crop if give_crop_name and sample.crop else "Unknown",
        lat=sample.lat,
        lng=sample.lng,
        requested_mode=mode,
    )
    result = SampleResult(
        sample_id=sample.sample_id,
        mode=mode,
        label=sample.label,
        is_plant_gold=sample.is_plant,
    )
    started = time.perf_counter()
    try:
        run = await orchestrator.run_diagnosis(payload)
    except Exception as exc:  # keep going; failures are counted in the summary
        result.error = f"{type(exc).__name__}: {exc}"[:500]
        result.latency_ms = int((time.perf_counter() - started) * 1000)
        return result

    result.latency_ms = int((time.perf_counter() - started) * 1000)
    diagnosis = run.final_diagnosis
    trace = run.agent_trace
    result.predicted_disease = diagnosis.disease_name or diagnosis.disease or ""
    # `is_plant` exists once the plant gate is merged; older schemas count as "plant".
    result.predicted_is_plant = bool(getattr(diagnosis, "is_plant", True))
    result.correct = sample.is_plant and label_matches(
        result.predicted_disease, sample.label, sample.aliases
    )
    result.tool_calls = trace.tool_calls_count
    result.failed_tool_calls = trace.failed_calls_count
    result.model_turns = trace.model_turns
    result.stop_condition = trace.stop_condition
    if trace.stop_condition in AGENT_FAILURE_STOPS:
        # The planner catches model errors and returns a placeholder diagnosis.
        # Surface the underlying error instead of scoring the placeholder.
        result.error = f"agent_failed:{trace.stop_condition}: {_first_step_error(trace)}"[:500]
        result.correct = False
    return result


def _first_step_error(trace: Any) -> str:
    for step in getattr(trace, "steps", []):
        tool_result = getattr(step, "tool_result", None)
        if tool_result is not None and getattr(tool_result, "error", None):
            return str(tool_result.error)
    return "no error text recorded"


def is_failed(row: SampleResult) -> bool:
    return bool(row.error) or row.stop_condition in AGENT_FAILURE_STOPS


async def run_evaluation(
    samples: list[Sample],
    modes: list[str],
    out_dir: Path,
    *,
    orchestrator_factory: Callable[[], Any],
    concurrency: int = 1,
    give_crop_name: bool = False,
    min_interval_seconds: float = 0.0,
    rate_limit_retries: int = 3,
    rate_limit_wait_seconds: float = 60.0,
    report_only: bool = False,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> list[SampleResult]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    previous = load_existing_results(results_path)

    if report_only:
        results = previous
    else:
        # Keep successful rows; failed rows (including swallowed agent failures) are retried.
        results = [row for row in previous if not is_failed(row)]
        done = {(row.sample_id, row.mode) for row in results}
        # Interleave modes per sample so a quota running out hurts every mode equally.
        pending = [
            (sample, mode) for sample in samples for mode in modes if (sample.sample_id, mode) not in done
        ]
        failed_previous = {(row.sample_id, row.mode): row for row in previous if is_failed(row)}
        if pending:
            try:
                await _run_pending(
                    pending,
                    results,
                    failed_previous,
                    results_path,
                    total=len(samples) * len(modes),
                    orchestrator=orchestrator_factory(),
                    concurrency=concurrency,
                    give_crop_name=give_crop_name,
                    min_interval_seconds=min_interval_seconds,
                    rate_limit_retries=rate_limit_retries,
                    rate_limit_wait_seconds=rate_limit_wait_seconds,
                    sleep=sleep,
                )
            except DailyQuotaExhausted as exc:
                print(f"\nStopped: {exc}")
                print("Progress is saved. Run the same command again after the quota resets.\n")

    label_aliases = _collect_label_aliases(samples)
    selected = [row for row in results if row.mode in modes]
    summaries = summarize(selected, label_aliases)
    table = format_markdown_table(summaries)
    error_table = format_error_table(selected)
    (out_dir / "summary.md").write_text(table + "\n\n" + error_table + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps([asdict(item) for item in summaries], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(table)
    print()
    print(error_table)
    return results


async def _run_pending(
    pending: list[tuple[Sample, str]],
    results: list[SampleResult],
    failed_previous: dict[tuple[str, str], SampleResult],
    results_path: Path,
    *,
    total: int,
    orchestrator: Any,
    concurrency: int,
    give_crop_name: bool,
    min_interval_seconds: float,
    rate_limit_retries: int,
    rate_limit_wait_seconds: float,
    sleep: Callable[[float], Any],
) -> None:
    semaphore = asyncio.Semaphore(max(1, concurrency))
    lock = asyncio.Lock()
    pacing = asyncio.Lock()
    stop = asyncio.Event()
    last_start = [0.0]

    async def paced_call(sample: Sample, mode: str) -> SampleResult:
        async with pacing:
            wait = min_interval_seconds - (time.monotonic() - last_start[0])
            if wait > 0:
                await sleep(wait)
            last_start[0] = time.monotonic()
        return await evaluate_sample(orchestrator, sample, mode, give_crop_name=give_crop_name)

    async def worker(sample: Sample, mode: str) -> None:
        async with semaphore:
            if stop.is_set():
                return
            row = await paced_call(sample, mode)
            attempt = 0
            while classify_error(row.error) == "rate_limit" and attempt < rate_limit_retries:
                attempt += 1
                delay = rate_limit_wait_seconds * attempt
                print(f"  rate limited on {mode} {sample.sample_id}; waiting {delay:.0f}s (retry {attempt})")
                await sleep(delay)
                row = await paced_call(sample, mode)
            if classify_error(row.error) == "daily_quota":
                stop.set()
        async with lock:
            results.append(row)
            failed_previous.pop((row.sample_id, row.mode), None)
            _rewrite_results(results_path, results + list(failed_previous.values()))
            status = "ok" if not row.error else f"error ({classify_error(row.error)})"
            print(f"[{len(results)}/{total}] {mode:<11} {sample.sample_id} {status}")

    await asyncio.gather(*(worker(sample, mode) for sample, mode in pending))
    _rewrite_results(results_path, results + list(failed_previous.values()))
    if stop.is_set():
        raise DailyQuotaExhausted("the API daily quota is used up")


def format_error_table(results: list[SampleResult]) -> str:
    counts: dict[tuple[str, str], int] = {}
    examples: dict[tuple[str, str], str] = {}
    for row in results:
        if not row.error:
            continue
        key = (row.mode, classify_error(row.error))
        counts[key] = counts.get(key, 0) + 1
        examples.setdefault(key, row.error.replace("|", "/").replace("\n", " ")[:160])
    if not counts:
        return "No errors."
    lines = ["| Mode | Error type | Count | Example |", "|---|---|---|---|"]
    for (mode, kind), count in sorted(counts.items()):
        lines.append(f"| {mode} | {kind} | {count} | {examples[(mode, kind)]} |")
    return "\n".join(lines)


def _rewrite_results(path: Path, results: list[SampleResult]) -> None:
    lines = [json.dumps(row.to_dict(), ensure_ascii=False) for row in results]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _collect_label_aliases(samples: list[Sample]) -> dict[str, list[str]]:
    aliases: dict[str, list[str]] = {}
    for sample in samples:
        if sample.is_plant and sample.label:
            aliases.setdefault(sample.label, [])
            for alias in sample.aliases:
                if alias not in aliases[sample.label]:
                    aliases[sample.label].append(alias)
    return aliases


def _optional_float(value: str | None) -> float | None:
    if value is None or not str(value).strip():
        return None
    return float(value)


def _default_orchestrator_factory():
    from core.agent.orchestrator import DiagnosisOrchestrator

    return DiagnosisOrchestrator()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--modes", default=",".join(ALL_MODES), help="Comma-separated subset of modes")
    parser.add_argument("--limit", type=int, default=None, help="Only use the first N samples")
    parser.add_argument("--concurrency", type=int, default=1, help="Parallel diagnoses (keep 1 on the free tier)")
    parser.add_argument(
        "--min-interval",
        type=float,
        default=8.0,
        help="Seconds between starting two diagnoses (agent mode makes several model calls each)",
    )
    parser.add_argument("--rate-limit-retries", type=int, default=3)
    parser.add_argument("--rate-limit-wait", type=float, default=60.0, help="Seconds to wait after a 429")
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Do not call the API; rebuild summary.md from results.jsonl",
    )
    parser.add_argument(
        "--give-crop-name",
        action="store_true",
        help="Pass the crop name as the user-provided plant name (easier setting)",
    )
    args = parser.parse_args()

    modes = [mode.strip() for mode in args.modes.split(",") if mode.strip()]
    unknown = set(modes) - set(ALL_MODES)
    if unknown:
        parser.error(f"Unknown modes: {', '.join(sorted(unknown))}")

    samples = load_manifest(args.manifest)
    if args.limit:
        samples = samples[: args.limit]

    asyncio.run(
        run_evaluation(
            samples,
            modes,
            args.out,
            orchestrator_factory=_default_orchestrator_factory,
            concurrency=args.concurrency,
            give_crop_name=args.give_crop_name,
            min_interval_seconds=args.min_interval,
            rate_limit_retries=args.rate_limit_retries,
            rate_limit_wait_seconds=args.rate_limit_wait,
            report_only=args.report_only,
        )
    )


if __name__ == "__main__":
    main()
