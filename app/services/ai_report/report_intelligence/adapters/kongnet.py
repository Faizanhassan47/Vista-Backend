"""KongNet-Det analysis → standardized mitotic-candidate report finding."""

from __future__ import annotations

from app.services.ai_report.report_intelligence.normalizer import standardize_finding


def adapt_kongnet_analysis(row: dict, *, report_eligible: bool = False, candidate_count: int | None = None) -> dict:
    count = candidate_count
    if count is None:
        count = int(row.get("total_nuclei") or 0)
    measurements = [{"name": "mitotic_candidates", "value": int(count), "unit": "count"}]
    density = row.get("nuclear_density")
    if density is not None:
        measurements.append({"name": "candidate_density", "value": float(density), "unit": "per_mm2"})

    return standardize_finding(
        finding_id=f"KNG-{row.get('id')}",
        modality="Pathology",
        source_model=row.get("model_name") or "KongNet-Det",
        model_version=row.get("model_version") or "",
        finding_type="mitotic_candidates",
        label="KongNet mitotic candidates",
        source_image_id=str(row["slide_id"]) if row.get("slide_id") is not None else None,
        slide_id=row.get("slide_id"),
        case_id=row.get("case_id"),
        review_status="Accepted" if report_eligible else "Unreviewed",
        score_calibration_status="uncalibrated",
        report_eligible=report_eligible,
        provenance={
            "source_kind": "ai_analyses",
            "source_analysis_id": row.get("id"),
            "feature_code": "MITOTIC_DETECTION",
        },
        measurements=measurements,
        narrative_facts={
            "mitotic_candidates": int(count),
            "candidate_density_per_mm2": density,
            "slide_label": row.get("slide_label"),
        },
    )
