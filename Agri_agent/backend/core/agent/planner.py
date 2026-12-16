"""Iterative planner for tool-augmented multimodal diagnosis.

This module implements the algorithmic shift from static prompting to an
uncertainty-aware plan-act-observe loop. The backend asks the model to request
one tool at a time, executes that tool, feeds the observation back, and stops
when a grounded final diagnosis is available or a safety limit is reached.

Internal planner/debug errors should remain in backend traces and logs. Any
frontend-visible fallback summaries produced here must stay localized and safe
for demos or presentations.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

from core.agent.llm_client import MultimodalLLMClient
from core.agent.prompts import build_agent_system_prompt, build_agent_turn_prompt
from core.agent.schemas import (
    AgentStep,
    AgentTrace,
    DiagnosisInput,
    DiagnosisMode,
    FinalAnswerDraft,
    FinalDiagnosis,
    PlannerDecision,
    ToolCall,
    ToolDefinition,
    ToolResult,
)
from core.agent.tools import GroundingToolbox

logger = logging.getLogger(__name__)

_MESSAGE_CATALOG = {
    "zh": {
        "planner_call_failed_public": "本次 Agent 未成功完成外部工具规划，最终结果主要基于图像内容生成。",
        "planner_call_failed_summary": "Agent 规划步骤未成功完成。",
        "malformed_decision_public": "本次 Agent 未返回有效的工具规划结果，最终结果主要基于图像内容生成。",
        "malformed_decision_summary": "Agent 返回的工具规划结果无效。",
        "tool_not_available_public": "本次 Agent 请求了当前不可用的外部工具，最终结果主要基于已获得的信息生成。",
        "tool_not_available_summary": "所请求的外部工具在本次运行中不可用。",
        "final_answer_failed_public": "本次 Agent 未成功完成最终诊断生成，系统已返回更保守的回退结果。",
        "final_answer_failed_summary": "最终诊断生成步骤未成功完成。",
        "no_successful_tools": "本次 Agent 未成功完成外部工具调用，诊断结果主要基于图像内容生成。",
        "no_tools_needed": "本次 Agent 未调用外部工具，诊断结果主要基于图像和用户说明生成。",
        "partial_tool_failure": "部分外部工具未成功完成，因此结果仍带有一定不确定性。",
        "weather_success": "已获取近期天气信息，用于辅助判断环境条件是否支持该诊断。",
        "weather_success_with_values": "已获取近期天气信息（近 7 天平均温度 {avg}°C，累计降雨 {rain} mm），用于辅助判断环境条件是否支持该诊断。",
        "kb_success": "已检索到 {count} 条农业知识库参考信息，用于辅助验证诊断和处理建议。",
        "kb_empty": "已完成农业知识库检索，但未找到高度相关的参考信息。",
        "web_success": "已检索到 {count} 条外部农业来源，用于辅助验证时效性或区域性建议。",
        "web_empty": "已完成外部农业检索，但未获得可用的结果。",
        "generic_tool_success": "已完成一次外部证据获取，用于辅助当前诊断。",
        "fallback_plant_species": "未明确植物种类",
        "fallback_disease": "暂时无法完成可靠诊断",
        "fallback_confidence": "低",
        "fallback_severity": "未知",
        "fallback_reasoning_summary": "本次 Agent 未能完成稳定的外部证据规划与整合，因此无法给出高置信度的最终诊断。",
        "fallback_analysis": (
            "系统在外部证据规划或最终结构化生成阶段未成功完成流程。"
            "本次结果主要基于上传图像和用户说明，建议补充更清晰的整株图、病斑特写和症状时间线后重新诊断。"
        ),
        "fallback_actions": [
            "补充上传更清晰的叶片特写和整株照片。",
            "在备注中补充发病时间、扩散速度和近期管理措施。",
            "若作物风险较高，请尽快联系当地农艺师或植保人员现场确认。",
        ],
        "fallback_uncertainty": "本次 Agent 未能稳定完成外部工具规划或最终生成，因此结果不确定性较高。",
        "fallback_grounding_summary": "本次运行未能稳定完成外部证据获取与整合，最终结果主要基于图像与用户提供的信息。",
    },
    "en": {
        "planner_call_failed_public": "The agent did not complete external tool planning successfully in this run, so the final diagnosis was generated mainly from image analysis.",
        "planner_call_failed_summary": "The agent planning step did not complete successfully.",
        "malformed_decision_public": "The agent did not return a valid tool-planning decision in this run, so the final diagnosis was generated mainly from image analysis.",
        "malformed_decision_summary": "The agent returned an invalid tool-planning decision.",
        "tool_not_available_public": "The agent requested a tool that was not available for this run, so the final diagnosis was generated mainly from the evidence already available.",
        "tool_not_available_summary": "The requested external tool was not available in this run.",
        "final_answer_failed_public": "The agent did not complete final diagnosis generation successfully in this run, so a more conservative fallback result was returned.",
        "final_answer_failed_summary": "The final diagnosis generation step did not complete successfully.",
        "no_successful_tools": "External tool calling did not complete successfully in this run; the diagnosis was generated mainly from image analysis.",
        "no_tools_needed": "No external tools were used in this run; the diagnosis was generated mainly from image analysis and user notes.",
        "partial_tool_failure": "Some requested external tools did not complete successfully, so the diagnosis still carries uncertainty.",
        "weather_success": "Recent weather history was retrieved to assess whether environmental conditions support the diagnosis.",
        "weather_success_with_values": "Recent weather history was retrieved (7-day average temperature {avg}°C, total rainfall {rain} mm) to assess whether environmental conditions support the diagnosis.",
        "kb_success": "{count} agriculture knowledge-base reference(s) were retrieved to help validate the diagnosis and management advice.",
        "kb_empty": "The agriculture knowledge-base search completed, but no highly relevant references were found.",
        "web_success": "{count} external agriculture source(s) were retrieved to help validate time-sensitive or region-sensitive advice.",
        "web_empty": "The external agriculture search completed, but no usable results were returned.",
        "generic_tool_success": "An external evidence retrieval step completed and was used to support the diagnosis.",
        "fallback_plant_species": "Plant species uncertain",
        "fallback_disease": "Reliable diagnosis could not be finalized",
        "fallback_confidence": "Low",
        "fallback_severity": "Unknown",
        "fallback_reasoning_summary": "The agent could not complete stable external evidence planning and integration in this run, so a high-confidence final diagnosis was not possible.",
        "fallback_analysis": (
            "The system did not complete the external evidence planning or final structured generation stages successfully. "
            "This result relies mainly on the uploaded images and user notes. Re-run the diagnosis with clearer whole-plant photos, lesion close-ups, and a symptom timeline if possible."
        ),
        "fallback_actions": [
            "Upload clearer close-up images of affected leaves and a full-plant photo.",
            "Add symptom timing, spread pattern, and recent management actions to the notes.",
            "Consult a local agronomist or plant health specialist promptly if crop risk is high.",
        ],
        "fallback_uncertainty": "The agent did not complete external tool planning or final generation reliably in this run, so the result remains highly uncertain.",
        "fallback_grounding_summary": "External evidence acquisition and integration did not complete reliably in this run, so the result relied mainly on the uploaded images and user-provided notes.",
    },
}


class DiagnosisAgentPlanner:
    """Planner for selective evidence acquisition and grounded diagnosis."""

    def __init__(
        self,
        *,
        llm_client: MultimodalLLMClient,
        toolbox: GroundingToolbox,
        max_iterations: int | None = None,
    ) -> None:
        self.llm_client = llm_client
        self.toolbox = toolbox
        self.max_iterations = int(max_iterations or os.getenv("AGENT_MAX_TOOL_ITERATIONS", "4"))

    async def run(self, payload: DiagnosisInput) -> tuple[FinalDiagnosis, AgentTrace]:
        available_tools = self.toolbox.available_tools(payload)
        trace = AgentTrace(mode_used=DiagnosisMode.AGENT)
        tool_cache: dict[str, ToolResult] = {}
        started = time.perf_counter()
        language = _supported_language(payload.lang)

        for step_index in range(1, self.max_iterations + 1):
            observation_blocks = self._build_observation_blocks(trace)
            trace_lines = trace.summary_lines()
            try:
                decision = await self.llm_client.generate_structured_output(
                    system_instruction=build_agent_system_prompt(
                        payload, available_tools=available_tools, final_answer_only=False
                    ),
                    user_prompt=build_agent_turn_prompt(
                        payload,
                        trace_lines=trace_lines,
                        observation_blocks=observation_blocks,
                        final_answer_only=False,
                    ),
                    image_paths=payload.image_paths,
                    response_schema=PlannerDecision,
                )
                trace.model_turns += 1
            except Exception as exc:
                logger.exception("Planner model call failed before a tool or final answer was produced.")
                trace.steps.append(
                    AgentStep(
                        step_index=step_index,
                        public_rationale=_message(language, "planner_call_failed_public"),
                        status="failed",
                        stop_condition="planner_call_failed",
                        tool_result=ToolResult(
                            tool_name="planner",
                            status="failed",
                            summary=_message(language, "planner_call_failed_summary"),
                            error=str(exc),
                        ),
                    )
                )
                trace.failed_calls_count += 1
                trace.stop_condition = "planner_call_failed"
                break

            if decision.decision_type == "final_answer" and decision.final_answer is not None:
                trace.stop_condition = "model_returned_final_answer"
                trace.total_latency_ms = int((time.perf_counter() - started) * 1000)
                return self._upgrade_planner_final_answer(
                    decision.final_answer, language=payload.lang
                ), trace

            if decision.decision_type != "tool_call" or decision.tool_call is None:
                malformed_detail = json.dumps(decision.model_dump(mode="json"), ensure_ascii=False)
                logger.warning("Planner returned malformed decision: %s", malformed_detail)
                trace.steps.append(
                    AgentStep(
                        step_index=step_index,
                        public_rationale=_message(language, "malformed_decision_public"),
                        status="failed",
                        stop_condition="malformed_planner_decision",
                        tool_result=ToolResult(
                            tool_name="planner",
                            status="failed",
                            summary=_message(language, "malformed_decision_summary"),
                            error=malformed_detail,
                        ),
                    )
                )
                trace.failed_calls_count += 1
                trace.stop_condition = "malformed_planner_decision"
                break

            tool_call = decision.tool_call
            if tool_call.tool_name not in {tool.name for tool in available_tools}:
                unavailable_detail = json.dumps(
                    {
                        "tool_name": tool_call.tool_name,
                        "arguments": tool_call.arguments.to_payload(),
                    },
                    ensure_ascii=False,
                )
                logger.warning("Planner requested unavailable tool: %s", unavailable_detail)
                trace.steps.append(
                    AgentStep(
                        step_index=step_index,
                        public_rationale=_message(language, "tool_not_available_public"),
                        tool_call=tool_call,
                        status="failed",
                        stop_condition="tool_not_available",
                        tool_result=ToolResult(
                            tool_name=tool_call.tool_name,
                            status="failed",
                            summary=_message(language, "tool_not_available_summary"),
                            error=unavailable_detail,
                        ),
                    )
                )
                trace.failed_calls_count += 1
                trace.stop_condition = "tool_not_available"
                break

            tool_result, was_redundant = await self._execute_tool_with_cache(
                tool_call=tool_call,
                payload=payload,
                tool_cache=tool_cache,
            )
            trace.tool_calls_count += 1
            if was_redundant:
                trace.redundant_calls_count += 1
            if tool_result.status != "success":
                trace.failed_calls_count += 1

            trace.steps.append(
                AgentStep(
                    step_index=step_index,
                    public_rationale=decision.public_rationale or tool_call.rationale,
                    tool_call=tool_call,
                    tool_result=tool_result,
                    status=tool_result.status,
                )
            )

        final_answer = await self._generate_forced_final_answer(
            payload=payload,
            trace=trace,
            available_tools=available_tools,
        )
        if not trace.stop_condition:
            trace.stop_condition = "max_tool_iterations_reached"
        trace.total_latency_ms = int((time.perf_counter() - started) * 1000)
        return final_answer, trace

    async def _execute_tool_with_cache(
        self,
        *,
        tool_call: ToolCall,
        payload: DiagnosisInput,
        tool_cache: dict[str, ToolResult],
    ) -> tuple[ToolResult, bool]:
        cache_key = json.dumps(
            {
                "tool_name": tool_call.tool_name,
                "arguments": tool_call.arguments.to_payload(),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        if cache_key in tool_cache:
            cached_result = tool_cache[cache_key].model_copy(update={"cached": True})
            return cached_result, True

        tool_result = await self.toolbox.execute_tool(tool_call, payload)
        tool_cache[cache_key] = tool_result
        return tool_result, False

    async def _generate_forced_final_answer(
        self,
        *,
        payload: DiagnosisInput,
        trace: AgentTrace,
        available_tools: list[ToolDefinition],
    ) -> FinalDiagnosis:
        observation_blocks = self._build_observation_blocks(trace)
        trace_lines = trace.summary_lines()
        try:
            final_answer = await self.llm_client.generate_structured_output(
                system_instruction=build_agent_system_prompt(
                    payload, available_tools=available_tools, final_answer_only=True
                ),
                user_prompt=build_agent_turn_prompt(
                    payload,
                    trace_lines=trace_lines,
                    observation_blocks=observation_blocks,
                    final_answer_only=True,
                ),
                image_paths=payload.image_paths,
                response_schema=FinalDiagnosis,
            )
            trace.model_turns += 1
            return final_answer
        except Exception as exc:
            language = _supported_language(payload.lang)
            logger.exception("Forced final diagnosis generation failed.")
            trace.steps.append(
                AgentStep(
                    step_index=len(trace.steps) + 1,
                    public_rationale=_message(language, "final_answer_failed_public"),
                    status="failed",
                    stop_condition="final_answer_generation_failed",
                    tool_result=ToolResult(
                        tool_name="final_answer",
                        status="failed",
                        summary=_message(language, "final_answer_failed_summary"),
                        error=str(exc),
                    ),
                )
            )
            trace.failed_calls_count += 1
            trace.stop_condition = "final_answer_generation_failed"
            return self._fallback_final_answer(payload=payload, trace=trace)

    def _build_observation_blocks(self, trace: AgentTrace) -> list[str]:
        blocks: list[str] = []
        for step in trace.steps:
            if not step.tool_call or not step.tool_result:
                continue
            payload = step.tool_result.output
            if (
                step.tool_call.tool_name == "search_agri_knowledge_base"
                and isinstance(payload, dict)
            ):
                blocks.append(
                    _build_kb_observation_block(
                        tool_name=step.tool_call.tool_name,
                        tool_result=step.tool_result,
                        payload=payload,
                    )
                )
                continue
            if isinstance(payload, (dict, list)):
                payload_text = json.dumps(payload, ensure_ascii=False, indent=2)
            else:
                payload_text = str(payload)
            max_chars = 2400 if step.tool_call.tool_name == "search_agri_knowledge_base" else 1400
            blocks.append(
                f"Tool: {step.tool_call.tool_name}\n"
                f"Status: {step.tool_result.status}\n"
                f"Summary: {step.tool_result.summary}\n"
                f"Observed output:\n{payload_text[:max_chars]}"
            )
        return blocks

    def _fallback_final_answer(
        self, *, payload: DiagnosisInput, trace: AgentTrace
    ) -> FinalDiagnosis:
        language = _supported_language(payload.lang)
        fallback_actions = _message_list(language, "fallback_actions")
        plant_species = payload.plant_name or _message(language, "fallback_plant_species")
        return FinalDiagnosis(
            plant_species=plant_species,
            disease=_message(language, "fallback_disease"),
            confidence=_message(language, "fallback_confidence"),
            severity=_message(language, "fallback_severity"),
            reasoning_summary=_message(language, "fallback_reasoning_summary"),
            analysis=_message(language, "fallback_analysis"),
            action="\n".join(
                f"{idx + 1}. {item}" for idx, item in enumerate(fallback_actions)
            ),
            recommended_actions=fallback_actions,
            uncertainty_notes=_message(language, "fallback_uncertainty"),
            source_grounding_summary=_message(language, "fallback_grounding_summary"),
            tool_trace_summary=build_user_facing_tool_trace_summary(payload, trace),
            language=language,
        )

    def _upgrade_planner_final_answer(
        self, draft: FinalAnswerDraft, *, language: str
    ) -> FinalDiagnosis:
        """Convert the planner-stage compact answer into the final diagnosis schema."""

        return draft.to_final_diagnosis(language=language)


def build_user_facing_tool_trace_summary(
    payload: DiagnosisInput, trace: AgentTrace
) -> list[str]:
    """Build localized report-safe summaries without leaking raw planner/debug details."""

    language = _supported_language(payload.lang)
    successful_lines: list[str] = []
    had_tool_attempt = False
    had_unsuccessful_tool = False

    for step in trace.steps:
        if not step.tool_call or not step.tool_result:
            continue
        had_tool_attempt = True
        if step.tool_result.status == "success":
            successful_lines.append(
                _build_successful_tool_summary(
                    language=language,
                    tool_name=step.tool_call.tool_name,
                    tool_result=step.tool_result,
                )
            )
        else:
            had_unsuccessful_tool = True

    if successful_lines:
        deduplicated = _dedupe_preserve_order(successful_lines)
        if had_unsuccessful_tool:
            deduplicated.append(_message(language, "partial_tool_failure"))
        return deduplicated

    if not had_tool_attempt and trace.stop_condition == "model_returned_final_answer":
        return [_message(language, "no_tools_needed")]

    return [_message(language, "no_successful_tools")]


def _build_successful_tool_summary(
    *, language: str, tool_name: str, tool_result: ToolResult
) -> str:
    output = tool_result.output if isinstance(tool_result.output, dict) else {}

    if tool_name == "get_weather_history":
        avg_temp = output.get("average_temperature_c")
        total_rain = output.get("total_rainfall_mm")
        if avg_temp is not None or total_rain is not None:
            avg_value = "N/A" if avg_temp is None else _format_number(avg_temp)
            rain_value = "0.0" if total_rain is None else _format_number(total_rain)
            return _message(
                language,
                "weather_success_with_values",
                avg=avg_value,
                rain=rain_value,
            )
        return _message(language, "weather_success")

    if tool_name == "search_agri_knowledge_base":
        results = output.get("results", [])
        count = len(results) if isinstance(results, list) else 0
        if count:
            return _build_kb_trace_summary(language=language, results=results)
        return _message(language, "kb_empty")

    if tool_name == "search_web_agriculture":
        results = output.get("results", [])
        count = len(results) if isinstance(results, list) else 0
        if count:
            return _message(language, "web_success", count=count)
        return _message(language, "web_empty")

    return _message(language, "generic_tool_success")


def _build_kb_trace_summary(*, language: str, results: list[dict[str, Any]]) -> str:
    top_references = []
    for item in results[:2]:
        title = str(item.get("title") or "Untitled reference").strip()
        source = str(item.get("source") or "").strip()
        disease = str(item.get("disease") or "").strip()
        if _supported_language(language) == "zh":
            details = []
            if source:
                details.append(source)
            if disease:
                details.append(f"病害方向: {disease}")
            if details:
                top_references.append(f"{title}（{'，'.join(details)}）")
            else:
                top_references.append(title)
        else:
            details = []
            if source:
                details.append(source)
            if disease:
                details.append(f"disease direction: {disease}")
            if details:
                top_references.append(f"{title} ({'; '.join(details)})")
            else:
                top_references.append(title)

    references_text = "；".join(top_references) if _supported_language(language) == "zh" else "; ".join(top_references)
    count = len(results)
    if _supported_language(language) == "zh":
        return (
            f"已检索到 {count} 条农业知识库参考信息，包括 {references_text}，"
            "用于支撑症状匹配、鉴别诊断、环境风险分析和管理建议。"
        )
    return (
        f"Retrieved {count} agriculture knowledge-base reference(s), including {references_text}, "
        "to support symptom matching, differential diagnosis, risk-factor analysis, and management advice."
    )


def _build_kb_observation_block(
    *,
    tool_name: str,
    tool_result: ToolResult,
    payload: dict[str, Any],
) -> str:
    sections = [
        f"Tool: {tool_name}",
        f"Status: {tool_result.status}",
        f"Summary: {tool_result.summary}",
    ]

    knowledge_block = str(payload.get("knowledge_evidence_block") or "").strip()
    if knowledge_block:
        sections.append("Knowledge evidence block:\n" + knowledge_block[:1800])

    top_sources = payload.get("top_sources")
    if isinstance(top_sources, list) and top_sources:
        source_lines = [
            _format_kb_source_line(item)
            for item in top_sources[:3]
            if _format_kb_source_line(item)
        ]
        if source_lines:
            sections.append("Top sources:\n" + "\n".join(source_lines))

    compact_payload = {
        "query": payload.get("query"),
        "query_source": payload.get("query_source"),
        "search_mode": payload.get("search_mode"),
        "result_count": payload.get("result_count"),
        "result_highlights": payload.get("result_highlights", [])[:3],
    }
    sections.append(
        "Observed output:\n"
        + json.dumps(compact_payload, ensure_ascii=False, indent=2)[:1200]
    )
    return "\n".join(section for section in sections if section)


def _format_kb_source_line(item: dict[str, Any]) -> str:
    if not isinstance(item, dict):
        return ""

    title = str(item.get("title") or "Untitled reference").strip()
    source = str(item.get("source") or "").strip()
    disease = str(item.get("disease") or "").strip()
    score = item.get("similarity_score")
    parts = [title]
    if source:
        parts.append(f"source={source}")
    if disease:
        parts.append(f"disease={disease}")
    if score not in (None, ""):
        parts.append(f"similarity={score}")
    return "- " + " | ".join(parts)


def _supported_language(language: str | None) -> str:
    normalized = (language or "en").lower()
    if normalized.startswith("zh"):
        return "zh"
    if normalized.startswith("en"):
        return "en"
    return "en"


def _message(language: str, key: str, **kwargs: Any) -> str:
    template = _MESSAGE_CATALOG[_supported_language(language)][key]
    if isinstance(template, str):
        return template.format(**kwargs)
    raise TypeError(f"Message '{key}' is not a string template.")


def _message_list(language: str, key: str) -> list[str]:
    values = _MESSAGE_CATALOG[_supported_language(language)][key]
    if isinstance(values, list):
        return list(values)
    raise TypeError(f"Message '{key}' is not a list template.")


def _format_number(value: Any) -> str:
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        text = f"{value:.1f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def _dedupe_preserve_order(lines: list[str]) -> list[str]:
    seen: set[str] = set()
    deduplicated: list[str] = []
    for line in lines:
        if line not in seen:
            deduplicated.append(line)
            seen.add(line)
    return deduplicated
