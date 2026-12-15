"""CAMELYON analysis → standardized tumor-region report finding."""

from __future__ import annotations

import json

from app.services.ai_report.report_intelligence.normalizer import standardize_finding


def adapt_camelyon_analysis(row: dict, *, report_eligible: bool = False) -> dict:
    summary = row.get("summary_json")
    if isinstance(summary, str):
        try:
            summary = json.loads(summary)
        except json.JSONDecodeError:
            summary = {}
    summary = summary if isinstance(summary, dict) else {}
    patch_count = summary.get("positive_patches") or summary.get("patch_count")
    measurements = []
    if patch_count is not None:
        measurements.append({"name": "positive_patches", "value": int(patch_count), "unit": "count"})
    mean_score = summary.get("mean_score") or summary.get("mean_probability")
    if mean_score is not None:
        measurements.append({"name": "mean_tumor_score", "value": float(mean_score), "unit": "uncalibrated_score"})

    return standardize_finding(
        finding_id=f"CAM-{row.get('id')}",
        modality="Pathology",
        source_model=row.get("model_name") or "Camelyon",
        model_version=row.get("model_version") or "",
        finding_type="tumor_region_candidates",
        label="CAMELYON tumor probability summary",
        source_image_id=str(row["slide_id"]) if row.get("slide_id") is not None else None,
        slide_id=row.get("slide_id"),
        case_id=row.get("case_id"),
        review_status="Accepted" if report_eligible else "Unreviewed",
        score=float(mean_score) if mean_score is not None else None,
        score_calibration_status="uncalibrated",
        report_eligible=report_eligible,
        provenance={
            "source_kind": "ai_analyses",
            "source_analysis_id": row.get("id"),
            "feature_code": "CAMELYON_TUMOR_DETECTION",
        },
        measurements=measurements,
        narrative_facts={
            "positive_patches": patch_count,
            "mean_tumor_score": mean_score,
            "slide_label": row.get("slide_label"),
        },
    )
