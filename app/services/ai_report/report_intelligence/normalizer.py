"""Standardized finding shape for report adapters."""

from __future__ import annotations

from typing import Any, Optional


def standardize_finding(
    *,
    finding_id: str,
    modality: str,
    source_model: str,
    model_version: str = "",
    finding_type: str,
    anatomical_location: Optional[str] = None,
    measurements: Optional[list[dict[str, Any]]] = None,
    source_image_id: Optional[str] = None,
    slide_id: Optional[int] = None,
    case_id: Optional[int] = None,
    evidence_finding_id: Optional[int] = None,
    review_status: str = "Unreviewed",
    score: Optional[float] = None,
    score_calibration_status: str = "uncalibrated",
    report_eligible: bool = False,
    label: Optional[str] = None,
    geometry: Optional[dict] = None,
    provenance: Optional[dict] = None,
    narrative_facts: Optional[dict] = None,
) -> dict:
    """Build one report finding. Never invent measurements or anatomy."""
    return {
        "finding_id": str(finding_id),
        "modality": modality,
        "source_model": source_model,
        "model_version": model_version or "",
        "finding_type": finding_type,
        "label": label,
        "anatomical_location": anatomical_location,
        "measurements": list(measurements or []),
        "source_image_id": source_image_id,
        "slide_id": slide_id,
        "case_id": case_id,
        "evidence_finding_id": evidence_finding_id,
        "review_status": review_status,
        "score": score,
        "score_calibration_status": score_calibration_status or "uncalibrated",
        "report_eligible": bool(report_eligible),
        "geometry": geometry,
        "provenance": provenance or {},
        "narrative_facts": narrative_facts or {},
    }
