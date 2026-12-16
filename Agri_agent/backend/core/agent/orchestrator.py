"""Diagnosis orchestration entrypoint for baseline and agent comparisons.

This module keeps the route layer stable while making the diagnosis algorithm
configurable. Each mode shares the same input/output contract, which makes
controlled comparison between static prompting and retrieval-grounded agentic
reasoning possible.
"""

from __future__ import annotations

import os

from core.agent.llm_client import MultimodalLLMClient, create_default_llm_client
from core.agent.planner import DiagnosisAgentPlanner, build_user_facing_tool_trace_summary
from core.agent.prompts import build_pipeline_prompt, build_single_shot_prompt
from core.agent.schemas import (
    AgentStep,
    AgentTrace,
    DiagnosisInput,
    DiagnosisMode,
    DiagnosisRunResult,
    ExternalSource,
    FinalDiagnosis,
    ToolCall,
)
from core.agent.tools import GroundingToolbox


def resolve_diagnosis_mode(requested_mode: str | DiagnosisMode | None) -> DiagnosisMode:
    """Resolve the active diagnosis mode from request override or environment."""

    if isinstance(requested_mode, DiagnosisMode):
        return requested_mode
    if isinstance(requested_mode, str) and requested_mode.strip():
        normalized = requested_mode.strip().lower()
        try:
            return DiagnosisMode(normalized)
        except ValueError as exc:
            raise ValueError(
                "Invalid diagnosis mode. Use one of: single_shot, pipeline, agent."
            ) from exc

    default_mode = os.getenv("DIAGNOSIS_MODE", DiagnosisMode.PIPELINE.value)
    try:
        return DiagnosisMode(default_mode.lower())
    except ValueError as exc:
        raise ValueError(
            "Invalid DIAGNOSIS_MODE in environment. Use one of: single_shot, pipeline, agent."
        ) from exc


class DiagnosisOrchestrator:
    """Main entrypoint for running diagnosis experiments under a stable API."""

    def __init__(
        self,
        *,
        llm_client: MultimodalLLMClient | None = None,
        toolbox: GroundingToolbox | None = None,
        planner: DiagnosisAgentPlanner | None = None,
    ) -> None:
        self.llm_client = llm_client or create_default_llm_client()
        self.toolbox = toolbox or GroundingToolbox()
        self.planner = planner or DiagnosisAgentPlanner(
            llm_client=self.llm_client,
            toolbox=self.toolbox,
        )

    async def run_diagnosis(self, payload: DiagnosisInput) -> DiagnosisRunResult:
        mode = resolve_diagnosis_mode(payload.requested_mode)

        if mode == DiagnosisMode.SINGLE_SHOT:
            final_diagnosis, trace = await self._run_single_shot(payload)
        elif mode == DiagnosisMode.PIPELINE:
            final_diagnosis, trace = await self._run_pipeline(payload)
        else:
            final_diagnosis, trace = await self._run_agent(payload)

        weather_context = self._extract_weather_context(trace)
        external_sources = self._extract_external_sources(
            trace, final_diagnosis.external_sources_used
        )
        trace_summary = self._resolve_user_facing_trace_summary(
            payload=payload,
            mode=mode,
            final_diagnosis=final_diagnosis,
            trace=trace,
            weather_context=weather_context,
        )

        normalized_diagnosis = final_diagnosis.normalized(
            mode_used=mode,
            weather_context_used=weather_context,
            external_sources_used=external_sources,
            tool_trace_summary=trace_summary,
            fallback_language=payload.lang,
        )
        trace.mode_used = mode
        return DiagnosisRunResult(
            final_diagnosis=normalized_diagnosis,
            agent_trace=trace,
            weather_context=weather_context,
        )

    async def _run_single_shot(
        self, payload: DiagnosisInput
    ) -> tuple[FinalDiagnosis, AgentTrace]:
        system_prompt, user_prompt = build_single_shot_prompt(payload)
        final_diagnosis = await self.llm_client.generate_structured_output(
            system_instruction=system_prompt,
            user_prompt=user_prompt,
            image_paths=payload.image_paths,
            response_schema=FinalDiagnosis,
        )
        trace = AgentTrace(
            mode_used=DiagnosisMode.SINGLE_SHOT,
            stop_condition="single_pass_generation",
            model_turns=1,
        )
        return final_diagnosis, trace

    async def _run_pipeline(self, payload: DiagnosisInput) -> tuple[FinalDiagnosis, AgentTrace]:
        weather_result = None
        trace_steps: list[AgentStep] = []
        if payload.has_coordinates():
            weather_result = await self.toolbox.get_weather_history(lat=payload.lat, lon=payload.lng)
            trace_steps.append(
                AgentStep(
                    step_index=1,
                    public_rationale=(
                        "Pipeline baseline always injects weather when coordinates are available."
                    ),
                    tool_call=ToolCall(
                        tool_name="get_weather_history",
                        arguments={"lat": payload.lat, "lon": payload.lng},
                        rationale="Backend-enforced weather context for the pipeline baseline.",
                    ),
                    tool_result=weather_result,
                    status=weather_result.status,
                )
            )

        weather_context = (
            weather_result.output.get("summary")
            if weather_result and isinstance(weather_result.output, dict)
            else (weather_result.summary if weather_result else "No geolocation provided.")
        )
        system_prompt, user_prompt = build_pipeline_prompt(
            payload, weather_context=weather_context)
        final_diagnosis = await self.llm_client.generate_structured_output(
            system_instruction=system_prompt,
            user_prompt=user_prompt,
            image_paths=payload.image_paths,
            response_schema=FinalDiagnosis,
        )

        trace = AgentTrace(
            mode_used=DiagnosisMode.PIPELINE,
            steps=trace_steps,
            stop_condition="single_pass_generation_with_fixed_context",
            model_turns=1,
            tool_calls_count=1 if weather_result else 0,
            failed_calls_count=1 if weather_result and weather_result.status != "success" else 0,
        )
        return final_diagnosis, trace

    async def _run_agent(self, payload: DiagnosisInput) -> tuple[FinalDiagnosis, AgentTrace]:
        return await self.planner.run(payload)

    def _extract_weather_context(self, trace: AgentTrace) -> str | None:
        for step in trace.steps:
            if (
                step.tool_call
                and step.tool_call.tool_name == "get_weather_history"
                and step.tool_result
            ):
                if isinstance(step.tool_result.output, dict):
                    return step.tool_result.output.get("summary") or step.tool_result.summary
                return step.tool_result.summary
        return None

    def _extract_external_sources(
        self, trace: AgentTrace, existing_sources: list[ExternalSource]
    ) -> list[ExternalSource]:
        if existing_sources:
            merged = list(existing_sources)
        else:
            merged = []

        seen = {
            (source.source_type, source.title, source.url, source.snippet)
            for source in merged
        }
        for step in trace.steps:
            if not step.tool_call or not step.tool_result or not isinstance(step.tool_result.output, dict):
                continue
            if step.tool_call.tool_name not in {"search_web_agriculture", "search_agri_knowledge_base"}:
                continue
            for item in step.tool_result.output.get("results", []):
                source = ExternalSource(
                    source_type=item.get("source_type", "external"),
                    title=item.get("title", "Untitled source"),
                    snippet=item.get("snippet", ""),
                    url=item.get("url", ""),
                    source=item.get("source", ""),
                    timestamp=item.get("timestamp"),
                )
                key = (source.source_type, source.title,
                       source.url, source.snippet)
                if key not in seen:
                    merged.append(source)
                    seen.add(key)
        return merged

    def _resolve_user_facing_trace_summary(
        self,
        *,
        payload: DiagnosisInput,
        mode: DiagnosisMode,
        final_diagnosis: FinalDiagnosis,
        trace: AgentTrace,
        weather_context: str | None,
    ) -> list[str]:
        if final_diagnosis.tool_trace_summary:
            return list(final_diagnosis.tool_trace_summary)

        if mode == DiagnosisMode.AGENT:
            return build_user_facing_tool_trace_summary(payload, trace)

        language = _supported_language(payload.lang)
        if mode == DiagnosisMode.SINGLE_SHOT:
            return [_baseline_trace_message(language, "single_shot")]

        if weather_context:
            return [_baseline_trace_message(language, "pipeline_with_weather")]
        return [_baseline_trace_message(language, "pipeline_without_weather")]


def _supported_language(language: str | None) -> str:
    normalized = (language or "en").lower()
    if normalized.startswith("zh"):
        return "zh"
    if normalized.startswith("en"):
        return "en"
    return "en"


def _baseline_trace_message(language: str, key: str) -> str:
    messages = {
        "zh": {
            "single_shot": "本次为单轮诊断模式，未调用外部工具。",
            "pipeline_with_weather": "本次为流水线模式，系统按固定流程注入了天气信息。",
            "pipeline_without_weather": "本次为流水线模式，但由于缺少地理位置，未注入天气信息。",
        },
        "en": {
            "single_shot": "This run used the single-shot baseline and did not call external tools.",
            "pipeline_with_weather": "This run used the pipeline baseline with backend-injected weather context.",
            "pipeline_without_weather": "This run used the pipeline baseline without weather context because no geolocation was available.",
        },
    }
    return messages[_supported_language(language)][key]
