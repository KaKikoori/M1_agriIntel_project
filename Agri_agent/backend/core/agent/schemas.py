"""Shared schemas for diagnosis modes, grounding metadata, and evaluation traces.

These models make the algorithmic upgrade explicit in code. The old system only
needed a final diagnosis payload. The new system also tracks external evidence,
uncertainty notes, and public tool traces so that baseline and agent behavior
can be compared experimentally.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DiagnosisMode(str, Enum):
    """Diagnosis settings used for algorithm comparison."""

    SINGLE_SHOT = "single_shot"
    PIPELINE = "pipeline"
    AGENT = "agent"


class DiagnosisInput(BaseModel):
    """Multimodal request payload normalized for all diagnosis modes."""

    image_paths: list[str] = Field(default_factory=list)
    notes: str = ""
    lang: str = "zh"
    plant_name: str = "Unknown"
    lat: Optional[float] = None
    lng: Optional[float] = None
    requested_mode: Optional[str] = None

    def has_coordinates(self) -> bool:
        return self.lat is not None and self.lng is not None


class ToolDefinition(BaseModel):
    """Prompt-visible tool spec used by the planner."""

    name: str
    description: str
    parameters: dict[str, str] = Field(default_factory=dict)
    when_to_use: str = ""


class ToolArguments(BaseModel):
    """Gemini-safe fixed tool argument set for all current grounding tools."""

    query: Optional[str] = None
    top_k: Optional[int] = None
    lat: Optional[float] = None
    lon: Optional[float] = None

    def to_payload(self) -> dict[str, Any]:
        """Return only the arguments explicitly provided by the model."""

        return self.model_dump(mode="json", exclude_none=True)


class ToolCall(BaseModel):
    """A single backend-executed tool request proposed by the model."""

    tool_name: str
    arguments: ToolArguments = Field(default_factory=ToolArguments)
    rationale: str = ""


class ToolResult(BaseModel):
    """Normalized observation returned after tool execution."""

    tool_name: str
    status: str = "success"
    summary: str = ""
    output: Any = None
    latency_ms: int = 0
    cached: bool = False
    error: Optional[str] = None


class ExternalSource(BaseModel):
    """A cited external evidence source used to ground a diagnosis."""

    source_type: str
    title: str
    snippet: str
    url: str = ""
    source: str = ""
    timestamp: Optional[str] = None


class EvidenceItem(BaseModel):
    """A concise evidence statement tied to visible observations or tools."""

    claim: str
    support: str
    source_type: str = "image"
    source_title: str = ""


class AgentStep(BaseModel):
    """One observable plan-act-observe step in the agent loop."""

    step_index: int
    public_rationale: str = ""
    tool_call: Optional[ToolCall] = None
    tool_result: Optional[ToolResult] = None
    status: str = "completed"
    stop_condition: Optional[str] = None


class AgentTrace(BaseModel):
    """Structured trace stored for interpretability and evaluation."""

    model_config = ConfigDict(use_enum_values=True)

    mode_used: DiagnosisMode
    steps: list[AgentStep] = Field(default_factory=list)
    stop_condition: str = ""
    total_latency_ms: int = 0
    model_turns: int = 0
    tool_calls_count: int = 0
    failed_calls_count: int = 0
    redundant_calls_count: int = 0

    def summary_lines(self) -> list[str]:
        lines: list[str] = []
        for step in self.steps:
            if step.tool_call and step.tool_result:
                cached_label = " cached" if step.tool_result.cached else ""
                lines.append(
                    f"Step {step.step_index}: {step.tool_call.tool_name} "
                    f"[{step.tool_result.status}{cached_label}] - {step.tool_result.summary}"
                )
            elif step.tool_call:
                lines.append(
                    f"Step {step.step_index}: {step.tool_call.tool_name} - {step.public_rationale}"
                )
            else:
                lines.append(
                    f"Step {step.step_index}: {step.public_rationale}")
        return lines

    def text_summary(self) -> str:
        return "\n".join(self.summary_lines())


class FinalAnswerDraft(BaseModel):
    """Lightweight planner-stage answer used to reduce structured-output burden."""

    is_plant: bool = Field(
        default=True,
        description="False when the uploaded images do not show a real plant or plant part.",
    )
    plant_confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Model confidence (0 to 1) that the images show a real plant.",
    )
    plant_species: str = "Unknown"
    disease: str = "Unknown"
    confidence: str = "N/A"
    analysis: str = ""
    action: str = ""
    uncertainty_notes: str = ""

    def to_final_diagnosis(self, *, language: str) -> "FinalDiagnosis":
        """Upgrade a compact planner answer into the full final diagnosis schema."""

        return FinalDiagnosis(
            is_plant=self.is_plant,
            plant_confidence=self.plant_confidence,
            plant_species=self.plant_species,
            disease=self.disease,
            confidence=self.confidence,
            analysis=self.analysis,
            action=self.action,
            uncertainty_notes=self.uncertainty_notes,
            language=language or "zh",
        )


class FinalDiagnosis(BaseModel):
    """Final diagnosis payload used by both the frontend and evaluation logs."""

    model_config = ConfigDict(use_enum_values=True)

    is_plant: bool = Field(
        default=True,
        description="False when the uploaded images do not show a real plant or plant part.",
    )
    plant_confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Model confidence (0 to 1) that the images show a real plant.",
    )
    plant_species: str = "Unknown"
    disease: str = "Unknown"
    disease_name: Optional[str] = None
    confidence: str = "N/A"
    severity: str = "Unknown"
    reasoning_summary: str = ""
    analysis: str = ""
    evidence: list[EvidenceItem] = Field(default_factory=list)
    weather_context_used: Optional[str] = None
    external_sources_used: list[ExternalSource] = Field(default_factory=list)
    source_grounding_summary: str = ""
    recommended_actions: list[str] = Field(default_factory=list)
    action: str = ""
    language: str = "zh"
    disclaimers: list[str] = Field(default_factory=list)
    uncertainty_notes: str = ""
    tool_trace_summary: list[str] = Field(default_factory=list)
    mode_used: DiagnosisMode = DiagnosisMode.SINGLE_SHOT

    def normalized(
        self,
        *,
        mode_used: DiagnosisMode,
        weather_context_used: Optional[str] = None,
        external_sources_used: Optional[list[ExternalSource]] = None,
        tool_trace_summary: Optional[list[str]] = None,
        fallback_language: Optional[str] = None,
    ) -> "FinalDiagnosis":
        """Backfill legacy fields and evaluation metadata without losing compatibility."""

        data = self.model_dump()
        language = fallback_language or data.get("language") or "zh"
        data["language"] = language
        data["mode_used"] = mode_used
        data["disease_name"] = data.get("disease_name") or data.get("disease")

        merged_sources = external_sources_used if external_sources_used is not None else data.get(
            "external_sources_used", []
        )
        data["external_sources_used"] = merged_sources

        if weather_context_used:
            data["weather_context_used"] = weather_context_used

        if tool_trace_summary is not None:
            data["tool_trace_summary"] = tool_trace_summary

        if not data.get("recommended_actions") and data.get("action"):
            data["recommended_actions"] = _parse_actions(data["action"])

        if not data.get("action") and data.get("recommended_actions"):
            data["action"] = "\n".join(
                f"{idx + 1}. {item}" for idx, item in enumerate(data["recommended_actions"])
            )

        if not data.get("reasoning_summary"):
            data["reasoning_summary"] = _build_reasoning_summary(
                plant_species=data["plant_species"],
                disease=data["disease"],
                confidence=data["confidence"],
            )

        if not data.get("analysis"):
            data["analysis"] = _build_analysis_fallback(
                reasoning_summary=data["reasoning_summary"],
                evidence=data.get("evidence", []),
                source_grounding_summary=data.get(
                    "source_grounding_summary", ""),
                uncertainty_notes=data.get("uncertainty_notes", ""),
            )

        if not data.get("source_grounding_summary"):
            data["source_grounding_summary"] = _build_grounding_summary(
                mode_used=mode_used,
                weather_context_used=data.get("weather_context_used"),
                external_sources_used=data.get("external_sources_used", []),
            )

        if not data.get("disclaimers"):
            data["disclaimers"] = [_default_disclaimer(language)]

        return FinalDiagnosis.model_validate(data)


class PlannerDecision(BaseModel):
    """Structured planner output: request one tool or stop with a diagnosis."""

    decision_type: Literal["tool_call", "final_answer"] = Field(
        description="Either 'tool_call' or 'final_answer'."
    )
    public_rationale: str = Field(
        default="",
        description="A short public explanation suitable for logging. Do not reveal private reasoning.",
    )
    tool_call: Optional[ToolCall] = None
    final_answer: Optional[FinalAnswerDraft] = None

    @model_validator(mode="after")
    def validate_matching_branch(self) -> "PlannerDecision":
        """Enforce that planner outputs exactly one branch matching the decision type."""

        if self.decision_type == "tool_call":
            if self.tool_call is None or self.final_answer is not None:
                raise ValueError(
                    "PlannerDecision with decision_type='tool_call' requires tool_call and forbids final_answer."
                )
        elif self.final_answer is None or self.tool_call is not None:
            raise ValueError(
                "PlannerDecision with decision_type='final_answer' requires final_answer and forbids tool_call."
            )
        return self


class DiagnosisRunResult(BaseModel):
    """Combined diagnosis output and experimental trace for one request."""

    model_config = ConfigDict(use_enum_values=True)

    final_diagnosis: FinalDiagnosis
    agent_trace: AgentTrace
    weather_context: Optional[str] = None


PlannerDecision.model_rebuild()


def _parse_actions(action_text: str) -> list[str]:
    lines = [line.strip(" -\t") for line in action_text.splitlines()]
    return [line for line in lines if line]


def _build_reasoning_summary(*, plant_species: str, disease: str, confidence: str) -> str:
    return (
        f"The model identified {plant_species} with a primary diagnosis of {disease} "
        f"at approximately {confidence} confidence."
    )


def _build_analysis_fallback(
    *,
    reasoning_summary: str,
    evidence: list[dict[str, Any]] | list[EvidenceItem],
    source_grounding_summary: str,
    uncertainty_notes: str,
) -> str:
    sections = [reasoning_summary]
    if evidence:
        evidence_lines = []
        for item in evidence:
            if isinstance(item, EvidenceItem):
                evidence_lines.append(f"- {item.claim}: {item.support}")
            else:
                evidence_lines.append(
                    f"- {item.get('claim', 'Observed evidence')}: {item.get('support', '')}"
                )
        sections.append("Evidence:\n" + "\n".join(evidence_lines))
    if source_grounding_summary:
        sections.append(f"Grounding:\n{source_grounding_summary}")
    if uncertainty_notes:
        sections.append(f"Uncertainty:\n{uncertainty_notes}")
    return "\n\n".join(section for section in sections if section)


def _build_grounding_summary(
    *,
    mode_used: DiagnosisMode,
    weather_context_used: Optional[str],
    external_sources_used: list[dict[str, Any]] | list[ExternalSource],
) -> str:
    if mode_used == DiagnosisMode.SINGLE_SHOT:
        return (
            "No external grounding was used. The diagnosis relies on images and user-provided notes only."
        )

    source_count = len(external_sources_used or [])
    if mode_used == DiagnosisMode.PIPELINE:
        if weather_context_used:
            return (
                "The diagnosis was grounded by backend-injected weather history in a fixed single-pass pipeline."
            )
        return "The pipeline baseline ran without weather because no geolocation was provided."

    parts = []
    if weather_context_used:
        parts.append("weather history")
    if source_count:
        parts.append(f"{source_count} external source(s)")
    if parts:
        return (
            "The agent grounded its diagnosis through selective tool use, incorporating "
            + " and ".join(parts)
            + "."
        )
    return (
        "The agent did not acquire external evidence and therefore relied mainly on visual evidence and uncertainty reporting."
    )


def _default_disclaimer(language: str) -> str:
    normalized_language = (language or "en").lower()
    mapping = {
        "zh": "该结果用于农业决策支持，不能替代本地植保专家或农艺师的现场判断。",
        "en": "This result is decision support only and does not replace a local agronomist or plant pathologist.",
        "fr": "Ce resultat sert d'aide a la decision et ne remplace pas l'avis d'un agronome local.",
        "de": "Dieses Ergebnis dient nur als Entscheidungshilfe und ersetzt keine lokale fachliche Begutachtung.",
        "jp": "この結果は意思決定支援用であり、現地の農業専門家の判断に代わるものではありません。",
    }
    return mapping.get(normalized_language, mapping["en"])
