"""Provider-neutral multimodal LLM interface for diagnosis experiments.

The agent loop should not depend on a single model vendor. This abstraction
keeps planning/orchestration stable so Gemini, GPT, Claude, or other multimodal
tool-capable models can later be compared under the same backend algorithm.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from abc import ABC, abstractmethod
from typing import TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel

load_dotenv()

StructuredModel = TypeVar("StructuredModel", bound=BaseModel)


class MultimodalLLMClient(ABC):
    """Backend-facing interface for structured multimodal generation."""

    @abstractmethod
    async def generate_structured_output(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        image_paths: list[str],
        response_schema: type[StructuredModel],
        temperature: float = 0.2,
    ) -> StructuredModel:
        raise NotImplementedError


class GeminiLLMClient(MultimodalLLMClient):
    """Gemini implementation used for the first multimodal agent iteration."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str | None = None,
        max_retries: int = 2,
        retry_base_delay_seconds: float = 0.5,
    ) -> None:
        resolved_api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not resolved_api_key:
            raise RuntimeError("GEMINI_API_KEY is required for Gemini diagnosis runs.")
        self.client = genai.Client(api_key=resolved_api_key)
        self.model_name = model_name or os.getenv("DIAGNOSIS_MODEL", "gemini-2.5-flash")
        self.max_retries = max(0, int(max_retries))
        self.retry_base_delay_seconds = max(0.0, float(retry_base_delay_seconds))

    async def generate_structured_output(
        self,
        *,
        system_instruction: str,
        user_prompt: str,
        image_paths: list[str],
        response_schema: type[StructuredModel],
        temperature: float = 0.2,
    ) -> StructuredModel:
        return await asyncio.to_thread(
            self._generate_structured_output_sync,
            system_instruction,
            user_prompt,
            image_paths,
            response_schema,
            temperature,
        )

    def _generate_structured_output_sync(
        self,
        system_instruction: str,
        user_prompt: str,
        image_paths: list[str],
        response_schema: type[StructuredModel],
        temperature: float,
    ) -> StructuredModel:
        uploaded_files = []
        try:
            for path in image_paths:
                uploaded_files.append(self.client.files.upload(file=path))

            for attempt in range(self.max_retries + 1):
                try:
                    response = self.client.models.generate_content(
                        model=self.model_name,
                        contents=uploaded_files + [user_prompt],
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            response_mime_type="application/json",
                            response_schema=response_schema,
                            temperature=temperature,
                        ),
                    )
                    return self._parse_response(response=response, response_schema=response_schema)
                except Exception as exc:
                    if not self._should_retry(exc=exc, attempt=attempt):
                        raise
                    delay_seconds = self.retry_base_delay_seconds * (2 ** attempt)
                    if delay_seconds > 0:
                        time.sleep(delay_seconds)
        finally:
            for uploaded_file in uploaded_files:
                try:
                    self.client.files.delete(name=uploaded_file.name)
                except Exception:
                    # Cleanup failures should not mask the diagnosis result.
                    pass

        raise RuntimeError("The model did not return a usable structured response.")

    def _parse_response(
        self,
        *,
        response: object,
        response_schema: type[StructuredModel],
    ) -> StructuredModel:
        if getattr(response, "parsed", None) is not None:
            parsed = response.parsed
            if isinstance(parsed, response_schema):
                return parsed
            if isinstance(parsed, BaseModel):
                return response_schema.model_validate(parsed.model_dump())
            return response_schema.model_validate(parsed)

        response_text = getattr(response, "text", "") or ""
        if not response_text.strip():
            raise RuntimeError("The model returned an empty response.")
        return response_schema.model_validate(json.loads(response_text))

    def _should_retry(self, *, exc: Exception, attempt: int) -> bool:
        if attempt >= self.max_retries:
            return False

        error_text = str(exc)
        if "additionalProperties is not supported in the Gemini API." in error_text:
            return False

        retry_markers = (
            "503 UNAVAILABLE",
            "429 RESOURCE_EXHAUSTED",
            "SERVICE_UNAVAILABLE",
            "temporarily unavailable",
            "timed out",
            "timeout",
            "connection reset",
            "Connection aborted",
        )
        return any(marker in error_text for marker in retry_markers)


def create_default_llm_client() -> MultimodalLLMClient:
    provider = os.getenv("LLM_PROVIDER", "gemini").lower()
    if provider == "gemini":
        return GeminiLLMClient()

    # TODO: add OpenAI-, Claude-, or other provider-specific multimodal clients.
    raise NotImplementedError(f"LLM provider '{provider}' is not implemented yet.")
