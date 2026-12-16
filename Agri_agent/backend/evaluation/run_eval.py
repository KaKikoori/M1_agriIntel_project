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
            results.append(SampleResult.from_dict(json.loads(line)))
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
    return result


async def run_evaluation(
    samples: list[Sample],
    modes: list[str],
    out_dir: Path,
    *,
    orchestrator_factory: Callable[[], Any],
    concurrency: int = 2,
    give_crop_name: bool = False,
) -> list[SampleResult]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    results = load_existing_results(results_path)
    done = {(row.sample_id, row.mode) for row in results if not row.error}
    # Retry earlier failures instead of keeping them.
    results = [row for row in results if not row.error]

    pending = [(sample, mode) for mode in modes for sample in samples if (sample.sample_id, mode) not in done]
    if pending:
        orchestrator = orchestrator_factory()
        semaphore = asyncio.Semaphore(max(1, concurrency))
        lock = asyncio.Lock()

        async def worker(sample: Sample, mode: str) -> None:
            async with semaphore:
                row = await evaluate_sample(orchestrator, sample, mode, give_crop_name=give_crop_name)
            async with lock:
                results.append(row)
                _rewrite_results(results_path, results)
                status = "ok" if not row.error else "error"
                print(f"[{len(results)}/{len(samples) * len(modes)}] {mode:<11} {sample.sample_id} {status}")

        await asyncio.gather(*(worker(sample, mode) for sample, mode in pending))

    label_aliases = _collect_label_aliases(samples)
    summaries = summarize([row for row in results if row.mode in modes], label_aliases)
    table = format_markdown_table(summaries)
    (out_dir / "summary.md").write_text(table + "\n", encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps([asdict(item) for item in summaries], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(table)
    return results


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
    parser.add_argument("--concurrency", type=int, default=2, help="Parallel model calls (watch API rate limits)")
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
        )
    )


if __name__ == "__main__":
    main()
