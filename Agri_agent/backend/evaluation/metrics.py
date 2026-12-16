"""Label matching and metrics for diagnosis evaluation.

The model returns free-text disease names, so predictions are matched against a
gold label plus optional aliases by comparing word sets after normalization.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import mean, median
from typing import Iterable

HEALTHY_WORDS = {"healthy", "no disease", "none"}
_STOP_WORDS = {"leaf", "leaves", "disease", "the", "of", "on", "a"}


def normalize_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {word for word in words if word not in _STOP_WORDS}


def label_matches(prediction: str, label: str, aliases: Iterable[str] = ()) -> bool:
    """True when every word of the label (or of one alias) appears in the prediction."""

    predicted_words = normalize_words(prediction)
    if not predicted_words:
        return False

    candidates = [label, *aliases]
    if any(candidate.strip().lower() in HEALTHY_WORDS for candidate in candidates):
        return "healthy" in predicted_words

    for candidate in candidates:
        wanted = normalize_words(candidate)
        if wanted and wanted <= predicted_words:
            return True
    return False


@dataclass
class SampleResult:
    sample_id: str
    mode: str
    label: str
    is_plant_gold: bool
    predicted_disease: str = ""
    predicted_is_plant: bool = True
    correct: bool = False
    latency_ms: int = 0
    tool_calls: int = 0
    failed_tool_calls: int = 0
    model_turns: int = 0
    stop_condition: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> "SampleResult":
        known = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        return cls(**known)


@dataclass
class ModeSummary:
    mode: str
    samples: int
    errors: int
    accuracy: float | None
    macro_f1: float | None
    plant_gate_recall: float | None
    non_plant_rejection_rate: float | None
    median_latency_ms: float | None
    mean_tool_calls: float | None
    stop_conditions: dict[str, int] = field(default_factory=dict)


def macro_f1(pairs: list[tuple[str, str]]) -> float | None:
    """Macro-F1 over gold classes. Each pair is (gold_label, matched_label_or_other)."""

    if not pairs:
        return None
    labels = sorted({gold for gold, _ in pairs})
    tp: Counter = Counter()
    fp: Counter = Counter()
    fn: Counter = Counter()
    for gold, predicted in pairs:
        if gold == predicted:
            tp[gold] += 1
        else:
            fn[gold] += 1
            if predicted in labels:
                fp[predicted] += 1

    scores = []
    for label in labels:
        precision_den = tp[label] + fp[label]
        recall_den = tp[label] + fn[label]
        precision = tp[label] / precision_den if precision_den else 0.0
        recall = tp[label] / recall_den if recall_den else 0.0
        scores.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return sum(scores) / len(scores)


def summarize(results: list[SampleResult], label_aliases: dict[str, list[str]]) -> list[ModeSummary]:
    by_mode: dict[str, list[SampleResult]] = defaultdict(list)
    for result in results:
        by_mode[result.mode].append(result)

    summaries = []
    for mode, rows in by_mode.items():
        ok_rows = [row for row in rows if not row.error]
        plant_rows = [row for row in ok_rows if row.is_plant_gold]
        non_plant_rows = [row for row in ok_rows if not row.is_plant_gold]

        pairs = []
        for row in plant_rows:
            predicted = _resolve_predicted_label(row.predicted_disease, label_aliases)
            pairs.append((row.label, predicted))

        latencies = [row.latency_ms for row in ok_rows]
        summaries.append(
            ModeSummary(
                mode=mode,
                samples=len(rows),
                errors=len(rows) - len(ok_rows),
                accuracy=_ratio(sum(row.correct for row in plant_rows), len(plant_rows)),
                macro_f1=macro_f1(pairs),
                plant_gate_recall=_ratio(sum(row.predicted_is_plant for row in plant_rows), len(plant_rows)),
                non_plant_rejection_rate=_ratio(
                    sum(not row.predicted_is_plant for row in non_plant_rows), len(non_plant_rows)
                ),
                median_latency_ms=median(latencies) if latencies else None,
                mean_tool_calls=mean(row.tool_calls for row in ok_rows) if ok_rows else None,
                stop_conditions=dict(Counter(row.stop_condition for row in ok_rows)),
            )
        )
    order = {"single_shot": 0, "pipeline": 1, "agent": 2}
    return sorted(summaries, key=lambda item: order.get(item.mode, 99))


def _resolve_predicted_label(prediction: str, label_aliases: dict[str, list[str]]) -> str:
    for label, aliases in label_aliases.items():
        if label_matches(prediction, label, aliases):
            return label
    return "__other__"


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def format_markdown_table(summaries: list[ModeSummary]) -> str:
    header = (
        "| Mode | Samples | Errors | Accuracy | Macro-F1 | Plant recall | Non-plant rejected "
        "| Median latency (s) | Mean tool calls |\n"
        "|---|---|---|---|---|---|---|---|---|"
    )
    lines = [header]
    for item in summaries:
        lines.append(
            f"| {item.mode} | {item.samples} | {item.errors} | {_pct(item.accuracy)} | "
            f"{_num(item.macro_f1)} | {_pct(item.plant_gate_recall)} | "
            f"{_pct(item.non_plant_rejection_rate)} | "
            f"{_num(item.median_latency_ms / 1000 if item.median_latency_ms is not None else None, 1)} | "
            f"{_num(item.mean_tool_calls, 2)} |"
        )
    return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _num(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"
