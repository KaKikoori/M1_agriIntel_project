import os
import re
import shutil
import uuid
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session

from core.agent.orchestrator import DiagnosisOrchestrator
from core.agent.schemas import DiagnosisInput
from database import models
from database.connection import get_db
from routers.auth import get_current_user

router = APIRouter(prefix="/api/diagnose", tags=["Diagnosis"])

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

_ACTION_TEXT_KEYS = ("text", "action", "description")
_ACTION_CONTAINER_KEYS = ("recommended_actions", "actions", "items", "steps")
_INSTRUCTION_PATTERNS = (
    re.compile(
        r"^(provide|generate|create|return)\s+(a\s+)?diagnosis(\s+and\s+recommended actions?)?\b",
        re.IGNORECASE,
    ),
    re.compile(r"^(provide|generate|create|return)\s+(a\s+)?treatment plan\b", re.IGNORECASE),
    re.compile(
        r"^(provide|generate|create|return)\s+(recommended actions?|treatment recommendations?)\b",
        re.IGNORECASE,
    ),
)


_LEGACY_REJECTION_MARKERS = ("无法识别", "无法诊断")


def get_plant_confidence_threshold() -> float:
    """Minimum plant_confidence required before a diagnosis is persisted."""

    try:
        return float(os.getenv("PLANT_CONFIDENCE_THRESHOLD", "0.5"))
    except ValueError:
        return 0.5


def should_reject_as_non_plant(payload: dict, *, threshold: float | None = None) -> bool:
    """Decide from structured fields whether the upload is not a usable plant image.

    The primary signal is the model's `is_plant` flag and `plant_confidence` score.
    The old free-text markers are kept only as a fallback for older model outputs.
    """

    if threshold is None:
        threshold = get_plant_confidence_threshold()

    if payload.get("is_plant") is False:
        return True

    plant_confidence = payload.get("plant_confidence")
    if isinstance(plant_confidence, (int, float)) and plant_confidence < threshold:
        return True

    species = str(payload.get("plant_species", ""))
    disease = str(payload.get("disease", ""))
    return any(marker in species or marker in disease for marker in _LEGACY_REJECTION_MARKERS)


def remove_uploaded_files(paths: list[str]) -> None:
    """Delete saved uploads that will not be linked to a stored diagnosis."""

    for path in paths:
        full_path = path.lstrip("/")
        try:
            if os.path.exists(full_path):
                os.remove(full_path)
        except OSError as exc:
            print(f"Failed to remove rejected upload {full_path}: {exc}")


@lru_cache(maxsize=1)
def get_orchestrator() -> DiagnosisOrchestrator:
    return DiagnosisOrchestrator()


def _coerce_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value).strip()
    return ""


def looks_like_instruction(text: str) -> bool:
    """Filter prompt-like placeholders so they are not persisted as user-facing treatment text."""

    normalized = " ".join(text.strip().split())
    if not normalized:
        return False
    lowered = normalized.lower()
    return any(pattern.match(lowered) for pattern in _INSTRUCTION_PATTERNS)


def _normalize_action_candidate(value: object) -> str:
    if isinstance(value, str):
        text = value.strip()
        return "" if looks_like_instruction(text) else text

    if isinstance(value, dict):
        for key in _ACTION_TEXT_KEYS:
            text = _coerce_text(value.get(key))
            if text and not looks_like_instruction(text):
                return text
        for key in _ACTION_CONTAINER_KEYS:
            normalized = _normalize_action_candidate(value.get(key))
            if normalized:
                return normalized
        return ""

    if isinstance(value, list):
        items: list[str] = []
        for item in value:
            normalized = _normalize_action_candidate(item)
            if normalized:
                items.append(normalized)
        return "\n".join(f"{idx + 1}. {item}" for idx, item in enumerate(items))

    return ""


def normalize_action(payload: dict) -> str:
    """Prefer final treatment text and fall back to structured recommendations when needed."""

    primary_action = _normalize_action_candidate(payload.get("action"))
    if primary_action:
        return primary_action

    recommended_actions = _normalize_action_candidate(payload.get("recommended_actions"))
    if recommended_actions:
        return recommended_actions

    for field_name in (
        "treatment_plan",
        "management_plan",
        "final_recommendation",
        "recommendation",
        "treatment",
    ):
        candidate = _normalize_action_candidate(payload.get(field_name))
        if candidate:
            return candidate

    return ""


def normalize_tool_trace_summary(value: object) -> str:
    """Preserve string traces and join list traces without corrupting string values."""

    if isinstance(value, str):
        return value.strip()

    if isinstance(value, list):
        lines = [_coerce_text(item) for item in value]
        return "\n".join(line for line in lines if line)

    return ""


@router.post("/")
async def diagnose_plant(
    files: List[UploadFile] = File(...),
    notes: str = Form(""),
    lang: str = Form("zh"),
    plant_name: str = Form("Unknown"),
    lat: Optional[float] = Form(None),
    lng: Optional[float] = Form(None),
    mode: Optional[str] = Form(None),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist the upload, delegate diagnosis to the mode-controlled engine, and store results."""

    permanent_paths: list[str] = []
    try:
        for file in files[:3]:
            ext = os.path.splitext(file.filename or "")[1] or ".jpg"
            file_name = f"{uuid.uuid4()}{ext}"
            file_path = UPLOAD_DIR / file_name
            with file_path.open("wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            permanent_paths.append(f"/{UPLOAD_DIR.as_posix()}/{file_name}")

        local_full_paths = [path.lstrip("/") for path in permanent_paths]
        diagnosis_input = DiagnosisInput(
            image_paths=local_full_paths,
            notes=notes,
            lang=lang,
            plant_name=plant_name,
            lat=lat,
            lng=lng,
            requested_mode=mode,
        )

        # The route no longer assembles a fixed prompt inline. Instead it passes the request
        # to an orchestrator that can run a single-shot baseline, fixed pipeline, or agent loop.
        result = await get_orchestrator().run_diagnosis(diagnosis_input)
        final_diagnosis = result.final_diagnosis
        response_payload = final_diagnosis.model_dump(mode="json")

        if should_reject_as_non_plant(response_payload):
            # Zero-trust gate: non-plant uploads never reach the database or stay on disk.
            print("⚠️ Non-plant image detected; skipped database write and removed uploads.")
            remove_uploaded_files(permanent_paths)
            response_payload["rejected_as_non_plant"] = True
            return response_payload

        weather_context = result.weather_context or "No geolocation provided."
        new_diag = models.Diagnosis(
            user_id=current_user["id"],
            image_urls=permanent_paths,
            latitude=lat,
            longitude=lng,
            weather_context=weather_context,
            plant_species=response_payload.get("plant_species", "Unknown"),
            disease=response_payload.get("disease", "Unknown"),
            confidence=response_payload.get("confidence", "N/A"),
            analysis=response_payload.get("analysis", ""),
            # Persist only final user-facing treatment content, not prompt-like placeholders.
            action=normalize_action(response_payload),
            mode_used=response_payload.get("mode_used"),
            uncertainty_notes=response_payload.get("uncertainty_notes", ""),
            source_grounding_summary=response_payload.get("source_grounding_summary", ""),
            tool_trace_summary=normalize_tool_trace_summary(
                response_payload.get("tool_trace_summary")
            ),
            external_sources_used=response_payload.get("external_sources_used", []),
            agent_trace=result.agent_trace.model_dump(mode="json"),
        )
        db.add(new_diag)
        db.commit()
        db.refresh(new_diag)
        return response_payload
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        print(f"Diagnosis error: {exc}")
        raise HTTPException(status_code=500, detail=f"AI diagnosis exception: {exc}")


@router.get("/history")
async def get_diagnosis_history(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(models.Diagnosis)
        .filter(models.Diagnosis.user_id == current_user["id"])
        .order_by(models.Diagnosis.created_at.desc())
        .all()
    )


@router.delete("/{diag_id}")
async def delete_diagnosis(
    diag_id: int,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    diag = (
        db.query(models.Diagnosis)
        .filter(
            models.Diagnosis.id == diag_id,
            models.Diagnosis.user_id == current_user["id"],
        )
        .first()
    )

    if not diag:
        raise HTTPException(status_code=404, detail="Record not found or no permission to delete")

    if diag.image_urls:
        for path in diag.image_urls:
            full_path = path.lstrip("/")
            if os.path.exists(full_path):
                os.remove(full_path)

    db.delete(diag)
    db.commit()
    return {"message": "Record deleted successfully"}


@router.get("/stats")
async def get_diagnosis_stats(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        disease_stats = (
            db.query(models.Diagnosis.disease, func.count(models.Diagnosis.id).label("count"))
            .filter(models.Diagnosis.user_id == current_user["id"])
            .group_by(models.Diagnosis.disease)
            .order_by(func.count(models.Diagnosis.id).desc())
            .limit(5)
            .all()
        )

        seven_days_ago = datetime.utcnow() - timedelta(days=7)
        trend_stats = (
            db.query(
                cast(models.Diagnosis.created_at, Date).label("date"),
                func.count(models.Diagnosis.id).label("count"),
            )
            .filter(
                models.Diagnosis.user_id == current_user["id"],
                models.Diagnosis.created_at >= seven_days_ago,
            )
            .group_by(cast(models.Diagnosis.created_at, Date))
            .order_by(cast(models.Diagnosis.created_at, Date))
            .all()
        )

        return {
            "top_diseases": [{"name": item[0] if item[0] else "Unknown", "value": item[1]} for item in disease_stats],
            "daily_trend": [{"date": str(item[0]), "count": item[1]} for item in trend_stats],
        }
    except Exception as exc:
        print(f"Statistics aggregation failed: {exc}")
        raise HTTPException(status_code=500, detail="Data aggregation error")
