"""Adapter for pathologist-verified Evidence Map findings."""

from __future__ import annotations

from app.services.ai_report.report_intelligence.normalizer import standardize_finding


def adapt_evidence_finding(item: dict) -> dict:
    return standardize_finding(
        finding_id=f"EV-{item.get('id')}",
        modality="Pathology",
        source_model=item.get("model_name") or item.get("feature_code") or "Evidence Map",
        model_version=item.get("model_version") or "",
        finding_type=item.get("finding_type") or "evidence",
        label=item.get("label"),
        source_image_id=str(item["slide_id"]) if item.get("slide_id") is not None else None,
        slide_id=item.get("slide_id"),
        case_id=item.get("case_id"),
        evidence_finding_id=item.get("id"),
        review_status=item.get("review_status") or "Unreviewed",
        score=item.get("score"),
        score_calibration_status=item.get("score_calibration_status") or "uncalibrated",
        report_eligible=bool(item.get("report_eligible")),
        geometry=item.get("geometry"),
        provenance=item.get("provenance") or {},
        narrative_facts={
            "slide_label": item.get("slide_label"),
            "stain": item.get("stain"),
            "feature_code": item.get("feature_code"),
            "source_kind": item.get("source_kind"),
            "source_analysis_id": item.get("source_analysis_id"),
        },
    )
