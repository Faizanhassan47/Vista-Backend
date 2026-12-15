"""GrandQC analysis → standardized quality report finding."""

from __future__ import annotations

from app.services.ai_report.report_intelligence.normalizer import standardize_finding


def adapt_grandqc_analysis(row: dict, *, report_eligible: bool = False) -> dict:
    polygon_count = int(row.get("polygon_count") or 0)
    return standardize_finding(
        finding_id=f"GQC-{row.get('id')}",
        modality="Pathology",
        source_model=row.get("model_name") or "GrandQC",
        model_version=row.get("model_version") or "",
        finding_type="slide_quality",
        label="GrandQC tissue quality",
        source_image_id=str(row["slide_id"]) if row.get("slide_id") is not None else None,
        slide_id=row.get("slide_id"),
        case_id=row.get("case_id"),
        review_status="Accepted" if report_eligible else "Unreviewed",
        score_calibration_status="uncalibrated",
        report_eligible=report_eligible,
        provenance={
            "source_kind": "qc_analyses",
            "source_analysis_id": row.get("id"),
            "feature_code": "SLIDE_QUALITY_CONTROL",
        },
        measurements=[{"name": "artifact_polygons", "value": polygon_count, "unit": "count"}],
        narrative_facts={
            "artifact_polygons": polygon_count,
            "status": row.get("status"),
            "slide_label": row.get("slide_label"),
        },
    )
