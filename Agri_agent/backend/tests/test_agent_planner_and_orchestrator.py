import unittest

from core.agent.llm_client import MultimodalLLMClient
from core.agent.orchestrator import DiagnosisOrchestrator
from core.agent.planner import DiagnosisAgentPlanner, build_user_facing_tool_trace_summary
from core.agent.schemas import AgentStep, AgentTrace, DiagnosisInput, DiagnosisMode, FinalAnswerDraft, FinalDiagnosis, PlannerDecision, ToolCall, ToolResult
from core.agent.tools import GroundingToolbox


class FakeLLMClient(MultimodalLLMClient):
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def generate_structured_output(
        self,
        *,
        system_instruction,
        user_prompt,
        image_paths,
        response_schema,
        temperature=0.2,
    ):
        self.calls.append(
            {
                "response_schema": response_schema.__name__,
                "system_instruction": system_instruction,
                "user_prompt": user_prompt,
            }
        )
        if not self.responses:
            raise RuntimeError("No fake LLM responses left.")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, response_schema):
            return response
        if isinstance(response, dict):
            return response_schema.model_validate(response)
        return response_schema.model_validate(response.model_dump())


class StubToolbox(GroundingToolbox):
    def __init__(self):
        super().__init__(kb_dir="backend/docs/knowledge_base", web_search_provider="stub")
        self.call_count = 0

    async def execute_tool(self, tool_call, payload):
        self.call_count += 1
        return ToolResult(
            tool_name=tool_call.tool_name,
            status="success",
            summary="Retrieved curated late blight note.",
            output={
                "query": tool_call.arguments.query or "",
                "knowledge_evidence_items": [
                    {
                        "title": "Tomato Late Blight Reference",
                        "source": "tomato_late_blight_reference.md",
                        "source_url": "kb://tomato_late_blight_reference.md",
                        "disease": "late blight",
                        "key_symptoms": ["water-soaked lesions", "dark brown necrosis"],
                        "conditions": ["cool, wet weather"],
                        "management": "Remove infected leaves and reduce leaf wetness.",
                        "evidence_summary": "Reference disease: late blight.",
                        "similarity_score": 0.92,
                        "highlight": "title=Tomato Late Blight Reference; source=tomato_late_blight_reference.md; disease=late blight; symptoms=water-soaked lesions, dark brown necrosis; risk=cool, wet weather; management=Remove infected leaves and reduce leaf wetness.; similarity=0.92",
                    }
                ],
                "knowledge_evidence_block": (
                    "1. Disease: late blight\n"
                    "Key symptoms: water-soaked lesions; dark brown necrosis\n"
                    "Conditions: cool, wet weather\n"
                    "Management: Remove infected leaves and reduce leaf wetness.\n"
                    "Source: Tomato Late Blight Reference [tomato_late_blight_reference.md] (kb://tomato_late_blight_reference.md)\n"
                    "Similarity: 0.92\n"
                    "Evidence summary: Reference disease: late blight."
                ),
                "result_highlights": [
                    "title=Tomato Late Blight Reference; source=tomato_late_blight_reference.md; disease=late blight; symptoms=water-soaked lesions, dark brown necrosis; risk=cool, wet weather; management=Remove infected leaves and reduce leaf wetness.; similarity=0.92"
                ],
                "top_sources": [
                    {
                        "title": "Tomato Late Blight Reference",
                        "source": "tomato_late_blight_reference.md",
                        "source_url": "kb://tomato_late_blight_reference.md",
                        "disease": "late blight",
                        "matched_symptoms": ["water-soaked lesions", "dark brown necrosis"],
                        "favorable_conditions": ["cool, wet weather"],
                        "management_summary": "Remove infected leaves and reduce leaf wetness.",
                        "evidence_summary": "Reference disease: late blight.",
                        "similarity_score": 0.92,
                    }
                ],
                "results": [
                    {
                        "title": "Tomato Late Blight Reference",
                        "snippet": "Late blight risk is higher after cool, wet weather.",
                        "url": "kb://tomato_late_blight_reference.md",
                        "source_url": "kb://tomato_late_blight_reference.md",
                        "source": "tomato_late_blight_reference.md",
                        "source_type": "knowledge_base",
                        "disease": "late blight",
                        "knowledge_summary": "Tomato Late Blight Reference from tomato_late_blight_reference.md | disease=late blight | risk=cool, wet weather",
                    }
                ],
            },
        )


class StubPlanner:
    def __init__(self, *, final_diagnosis, trace):
        self.final_diagnosis = final_diagnosis
        self.trace = trace

    async def run(self, payload):
        return self.final_diagnosis, self.trace


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_planner_forces_final_answer_after_malformed_decision(self):
        llm = FakeLLMClient(
            [
                PlannerDecision.model_construct(
                    decision_type="tool_call",
                    public_rationale="Need evidence.",
                    tool_call=None,
                    final_answer=None,
                ),
                FinalDiagnosis(
                    plant_species="Tomato",
                    disease="Late blight",
                    confidence="82%",
                    analysis="Grounded final answer.",
                    action="1. Remove infected leaves.",
                    reasoning_summary="Weather and reference note support the diagnosis.",
                    language="en",
                ),
            ]
        )
        planner = DiagnosisAgentPlanner(llm_client=llm, toolbox=StubToolbox(), max_iterations=2)
        final_answer, trace = await planner.run(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="Dark lesions after rain",
                lang="en",
                plant_name="Tomato",
            )
        )

        self.assertEqual(final_answer.disease, "Late blight")
        self.assertEqual(trace.stop_condition, "malformed_planner_decision")
        self.assertEqual(trace.model_turns, 2)

    async def test_planner_accepts_compact_final_answer_draft(self):
        llm = FakeLLMClient(
            [
                PlannerDecision(
                    decision_type="final_answer",
                    public_rationale="Visual evidence is sufficient.",
                    final_answer=FinalAnswerDraft(
                        plant_species="Tomato",
                        disease="Powdery mildew",
                        confidence="81%",
                        analysis="Leaf surface powdering is visually consistent with powdery mildew.",
                        action="1. Remove heavily affected leaves.",
                        uncertainty_notes="Image quality limits confirmation of lesion spread.",
                    ),
                )
            ]
        )
        planner = DiagnosisAgentPlanner(llm_client=llm, toolbox=StubToolbox(), max_iterations=2)

        final_answer, trace = await planner.run(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="White powdery lesions on leaves",
                lang="en",
                plant_name="Tomato",
            )
        )

        self.assertIsInstance(final_answer, FinalDiagnosis)
        self.assertEqual(final_answer.disease, "Powdery mildew")
        self.assertEqual(final_answer.language, "en")
        self.assertEqual(trace.stop_condition, "model_returned_final_answer")
        self.assertEqual(trace.model_turns, 1)

    async def test_planner_failure_path_localizes_fallback_output_in_chinese(self):
        llm = FakeLLMClient(
            [
                RuntimeError("planner exploded"),
                RuntimeError("final generation exploded"),
            ]
        )
        planner = DiagnosisAgentPlanner(llm_client=llm, toolbox=StubToolbox(), max_iterations=2)

        final_answer, trace = await planner.run(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="叶片出现白色粉状斑块",
                lang="zh",
                plant_name="番茄",
            )
        )

        self.assertEqual(trace.stop_condition, "final_answer_generation_failed")
        self.assertEqual(
            trace.steps[0].public_rationale,
            "本次 Agent 未成功完成外部工具规划，最终结果主要基于图像内容生成。",
        )
        self.assertEqual(trace.steps[0].tool_result.error, "planner exploded")
        self.assertNotIn("planner exploded", final_answer.uncertainty_notes)
        self.assertEqual(
            final_answer.tool_trace_summary,
            ["本次 Agent 未成功完成外部工具调用，诊断结果主要基于图像内容生成。"],
        )
        self.assertEqual(final_answer.language, "zh")

    async def test_planner_failure_path_localizes_fallback_output_in_english(self):
        llm = FakeLLMClient(
            [
                RuntimeError("planner exploded"),
                RuntimeError("final generation exploded"),
            ]
        )
        planner = DiagnosisAgentPlanner(llm_client=llm, toolbox=StubToolbox(), max_iterations=2)

        final_answer, trace = await planner.run(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="White powdery lesions on leaves",
                lang="en",
                plant_name="Tomato",
            )
        )

        self.assertEqual(trace.stop_condition, "final_answer_generation_failed")
        self.assertEqual(
            trace.steps[0].public_rationale,
            "The agent did not complete external tool planning successfully in this run, so the final diagnosis was generated mainly from image analysis.",
        )
        self.assertEqual(trace.steps[0].tool_result.error, "planner exploded")
        self.assertNotIn("planner exploded", final_answer.uncertainty_notes)
        self.assertEqual(
            final_answer.tool_trace_summary,
            ["External tool calling did not complete successfully in this run; the diagnosis was generated mainly from image analysis."],
        )
        self.assertEqual(final_answer.language, "en")

    async def test_redundant_tool_calls_are_marked_cached(self):
        llm = FakeLLMClient(
            [
                PlannerDecision(
                    decision_type="tool_call",
                    public_rationale="Need KB evidence.",
                    tool_call=ToolCall(
                        tool_name="search_agri_knowledge_base",
                        arguments={"query": "tomato late blight"},
                        rationale="Validate treatment advice.",
                    ),
                ),
                PlannerDecision(
                    decision_type="tool_call",
                    public_rationale="Need the same KB evidence again.",
                    tool_call=ToolCall(
                        tool_name="search_agri_knowledge_base",
                        arguments={"query": "tomato late blight"},
                        rationale="Validate treatment advice again.",
                    ),
                ),
                FinalDiagnosis(
                    plant_species="Tomato",
                    disease="Late blight",
                    confidence="87%",
                    analysis="Grounded final answer after KB evidence.",
                    action="1. Remove infected leaves.\n2. Improve airflow.",
                    reasoning_summary="Repeated KB evidence supports the diagnosis.",
                    language="en",
                ),
            ]
        )
        toolbox = StubToolbox()
        planner = DiagnosisAgentPlanner(llm_client=llm, toolbox=toolbox, max_iterations=2)
        final_answer, trace = await planner.run(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="Dark lesions after rain",
                lang="en",
                plant_name="Tomato",
            )
        )

        self.assertEqual(final_answer.disease, "Late blight")
        self.assertEqual(trace.redundant_calls_count, 1)
        self.assertEqual(toolbox.call_count, 1)
        self.assertTrue(trace.steps[1].tool_result.cached)

    def test_planner_observation_blocks_prioritize_kb_evidence_block(self):
        planner = DiagnosisAgentPlanner(llm_client=FakeLLMClient([]), toolbox=StubToolbox(), max_iterations=2)
        trace = AgentTrace(
            mode_used=DiagnosisMode.AGENT,
            steps=[
                AgentStep(
                    step_index=1,
                    tool_call=ToolCall(
                        tool_name="search_agri_knowledge_base",
                        arguments={"query": "tomato late blight"},
                    ),
                    tool_result=ToolResult(
                        tool_name="search_agri_knowledge_base",
                        status="success",
                        summary="Retrieved curated late blight note.",
                        output={
                            "query": "tomato late blight",
                            "search_mode": "keyword-fallback",
                            "result_count": 1,
                            "result_highlights": [
                                "title=Tomato Late Blight Reference; source=tomato_late_blight_reference.md; disease=late blight; similarity=0.92"
                            ],
                            "knowledge_evidence_block": (
                                "1. Disease: late blight\n"
                                "Key symptoms: water-soaked lesions; dark brown necrosis\n"
                                "Conditions: cool, wet weather\n"
                                "Management: Remove infected leaves and reduce leaf wetness.\n"
                                "Source: Tomato Late Blight Reference [tomato_late_blight_reference.md]\n"
                                "Similarity: 0.92"
                            ),
                            "top_sources": [
                                {
                                    "title": "Tomato Late Blight Reference",
                                    "source": "tomato_late_blight_reference.md",
                                    "disease": "late blight",
                                    "similarity_score": 0.92,
                                }
                            ],
                            "results": [
                                {
                                    "title": "Tomato Late Blight Reference",
                                    "source": "tomato_late_blight_reference.md",
                                    "disease": "late blight",
                                }
                            ],
                        },
                    ),
                    status="success",
                )
            ],
        )

        blocks = planner._build_observation_blocks(trace)

        self.assertEqual(len(blocks), 1)
        self.assertIn("Knowledge evidence block:", blocks[0])
        self.assertIn("Disease: late blight", blocks[0])
        self.assertIn("Top sources:", blocks[0])
        self.assertLess(blocks[0].index("Knowledge evidence block:"), blocks[0].index("Observed output:"))

    def test_user_facing_tool_trace_summary_localizes_successful_tools(self):
        trace = AgentTrace(
            mode_used=DiagnosisMode.AGENT,
            steps=[
                AgentStep(
                    step_index=1,
                    tool_call=ToolCall(
                        tool_name="get_weather_history",
                        arguments={"lat": 10.0, "lon": 20.0},
                    ),
                    tool_result=ToolResult(
                        tool_name="get_weather_history",
                        status="success",
                        summary="Past 7 days weather: average 18.0°C, total rainfall 24.0mm.",
                        output={
                            "average_temperature_c": 18.0,
                            "total_rainfall_mm": 24.0,
                            "summary": "Past 7 days weather: average 18.0°C, total rainfall 24.0mm.",
                        },
                    ),
                    status="success",
                ),
                AgentStep(
                    step_index=2,
                    tool_call=ToolCall(
                        tool_name="search_agri_knowledge_base",
                        arguments={"query": "tomato late blight"},
                    ),
                    tool_result=ToolResult(
                        tool_name="search_agri_knowledge_base",
                        status="success",
                        summary="Retrieved curated late blight note.",
                        output={
                            "results": [
                                {
                                    "title": "Tomato Late Blight Reference",
                                    "source": "tomato_late_blight_reference.md",
                                    "disease": "late blight",
                                }
                            ]
                        },
                    ),
                    status="success",
                ),
            ],
            stop_condition="model_returned_final_answer",
            tool_calls_count=2,
        )

        summary = build_user_facing_tool_trace_summary(
            DiagnosisInput(lang="zh", plant_name="番茄"),
            trace,
        )

        self.assertTrue(summary)
        self.assertTrue(any("天气信息" in line for line in summary))
        self.assertTrue(any("知识库" in line for line in summary))
        self.assertTrue(any("Tomato Late Blight Reference" in line for line in summary))
        self.assertTrue(any("late blight" in line.lower() for line in summary))
        self.assertFalse(any("Past 7 days weather" in line for line in summary))


class OrchestratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_mode_normalizes_weather_grounding(self):
        llm = FakeLLMClient(
            [
                FinalDiagnosis(
                    plant_species="Tomato",
                    disease="Late blight",
                    confidence="90%",
                    analysis="Weather-grounded pipeline diagnosis.",
                    action="1. Remove infected leaves.",
                    reasoning_summary="The weather context supports a moisture-driven foliar disease.",
                    language="en",
                )
            ]
        )
        toolbox = StubToolbox()

        async def fake_weather(*, lat, lon):
            return ToolResult(
                tool_name="get_weather_history",
                status="success",
                summary="Past 7 days weather: average 18.0°C, total rainfall 24.0mm.",
                output={
                    "summary": "Past 7 days weather: average 18.0°C, total rainfall 24.0mm."
                },
            )

        toolbox.get_weather_history = fake_weather
        orchestrator = DiagnosisOrchestrator(llm_client=llm, toolbox=toolbox)
        result = await orchestrator.run_diagnosis(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="Lesions after rain",
                lang="en",
                plant_name="Tomato",
                lat=34.26,
                lng=108.95,
                requested_mode=DiagnosisMode.PIPELINE.value,
            )
        )

        self.assertEqual(result.final_diagnosis.mode_used, DiagnosisMode.PIPELINE)
        self.assertIn("18.0°C", result.final_diagnosis.weather_context_used)
        self.assertTrue(result.final_diagnosis.tool_trace_summary)

    async def test_orchestrator_preserves_planner_localized_tool_trace_summary(self):
        planner = StubPlanner(
            final_diagnosis=FinalDiagnosis(
                plant_species="番茄",
                disease="晚疫病",
                confidence="较高",
                analysis="基于可用信息的诊断结果。",
                action="1. 清除病叶。",
                language="zh",
                tool_trace_summary=["本次 Agent 未成功完成外部工具调用，诊断结果主要基于图像内容生成。"],
            ),
            trace=AgentTrace(
                mode_used=DiagnosisMode.AGENT,
                steps=[
                    AgentStep(
                        step_index=1,
                        public_rationale="Planner model call failed before a tool or final answer was produced.",
                        status="failed",
                        stop_condition="planner_call_failed",
                        tool_result=ToolResult(
                            tool_name="planner",
                            status="failed",
                            summary="Planner model call failed.",
                            error="planner exploded",
                        ),
                    )
                ],
                stop_condition="planner_call_failed",
            ),
        )
        orchestrator = DiagnosisOrchestrator(
            llm_client=FakeLLMClient([]),
            toolbox=StubToolbox(),
            planner=planner,
        )

        result = await orchestrator.run_diagnosis(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="白色粉状病斑",
                lang="zh",
                plant_name="番茄",
                requested_mode=DiagnosisMode.AGENT.value,
            )
        )

        self.assertEqual(
            result.final_diagnosis.tool_trace_summary,
            ["本次 Agent 未成功完成外部工具调用，诊断结果主要基于图像内容生成。"],
        )

    async def test_agent_mode_normalizes_planner_final_answer_draft(self):
        llm = FakeLLMClient(
            [
                PlannerDecision(
                    decision_type="final_answer",
                    public_rationale="Enough evidence from the image.",
                    final_answer=FinalAnswerDraft(
                        plant_species="Tomato",
                        disease="Powdery mildew",
                        confidence="81%",
                        analysis="Leaf surface powdering is visually consistent with powdery mildew.",
                        action="1. Remove heavily affected leaves.\n2. Improve airflow.",
                        uncertainty_notes="Image quality limits confirmation of lesion spread.",
                    ),
                )
            ]
        )
        orchestrator = DiagnosisOrchestrator(llm_client=llm, toolbox=StubToolbox())

        result = await orchestrator.run_diagnosis(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="White powdery lesions on leaves",
                lang="en",
                plant_name="Tomato",
                requested_mode=DiagnosisMode.AGENT.value,
            )
        )

        self.assertEqual(result.final_diagnosis.disease, "Powdery mildew")
        self.assertEqual(result.final_diagnosis.language, "en")
        self.assertEqual(
            result.final_diagnosis.recommended_actions,
            ["1. Remove heavily affected leaves.", "2. Improve airflow."],
        )
        self.assertEqual(result.final_diagnosis.mode_used, DiagnosisMode.AGENT)

    async def test_single_shot_baseline_uses_localized_trace_fallback(self):
        llm = FakeLLMClient(
            [
                FinalDiagnosis(
                    plant_species="番茄",
                    disease="白粉病",
                    confidence="中等",
                    analysis="基于图像与备注的诊断结果。",
                    action="1. 加强通风。",
                    language="zh",
                )
            ]
        )
        orchestrator = DiagnosisOrchestrator(llm_client=llm, toolbox=StubToolbox())

        result = await orchestrator.run_diagnosis(
            DiagnosisInput(
                image_paths=["uploads/test.jpg"],
                notes="叶面有白色粉状层",
                lang="zh",
                plant_name="番茄",
                requested_mode=DiagnosisMode.SINGLE_SHOT.value,
            )
        )

        self.assertEqual(
            result.final_diagnosis.tool_trace_summary,
            ["本次为单轮诊断模式，未调用外部工具。"],
        )


if __name__ == "__main__":
    unittest.main()
