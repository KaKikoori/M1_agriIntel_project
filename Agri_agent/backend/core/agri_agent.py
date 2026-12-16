"""Compatibility helpers for legacy one-shot diagnosis calls.

This module is kept as a thin wrapper so older imports do not break. The real
architecture now lives under `core.agent`, where baseline and agent modes share
an experiment-oriented interface.
"""

from __future__ import annotations

import asyncio

from core.agent.llm_client import create_default_llm_client
from core.agent.prompts import build_pipeline_prompt, build_single_shot_prompt
from core.agent.schemas import DiagnosisInput, DiagnosisMode, FinalDiagnosis


async def analyze_plant_disease_async(
    image_paths: list[str],
    user_notes: str = "",
    lang: str = "zh",
    plant_name: str = "Unknown",
    weather_context: str = "",
) -> FinalDiagnosis:
    """Run a legacy-compatible baseline diagnosis and return a structured model."""

    llm_client = create_default_llm_client()
    payload = DiagnosisInput(
        image_paths=image_paths,
        notes=user_notes,
        lang=lang,
        plant_name=plant_name,
    )
    if weather_context:
        system_prompt, user_prompt = build_pipeline_prompt(payload, weather_context=weather_context)
        diagnosis_mode = DiagnosisMode.PIPELINE
    else:
        system_prompt, user_prompt = build_single_shot_prompt(payload)
        diagnosis_mode = DiagnosisMode.SINGLE_SHOT

    final_diagnosis = await llm_client.generate_structured_output(
        system_instruction=system_prompt,
        user_prompt=user_prompt,
        image_paths=image_paths,
        response_schema=FinalDiagnosis,
    )
    return final_diagnosis.normalized(
        mode_used=diagnosis_mode,
        weather_context_used=weather_context or None,
        fallback_language=lang,
    )


def analyze_plant_disease(
    image_paths: list[str],
    user_notes: str = "",
    lang: str = "zh",
    plant_name: str = "Unknown",
    weather_context: str = "",
) -> str:
    """Legacy synchronous wrapper that returns JSON text."""

    result = asyncio.run(
        analyze_plant_disease_async(
            image_paths=image_paths,
            user_notes=user_notes,
            lang=lang,
            plant_name=plant_name,
            weather_context=weather_context,
        )
    )
    return result.model_dump_json(indent=2, ensure_ascii=False)
