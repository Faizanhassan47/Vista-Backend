"""HoVer-Net analysis → standardized quantitative report finding."""

from __future__ import annotations

from app.services.ai_report.report_intelligence.normalizer import standardize_finding


def adapt_hovernet_analysis(row: dict, *, report_eligible: bool = False) -> dict:
    total = int(row.get("total_nuclei") or 0)
    neoplastic = int(row.get("neoplastic_count") or 0)
    inflammatory = int(row.get("inflammatory_count") or 0)
    connective = int(row.get("connective_count") or 0)
    necrotic = int(row.get("necrotic_count") or 0)
    non_neoplastic = int(row.get("non_neoplastic_count") or 0)
    density = row.get("nuclear_density")
    measurements = [
        {"name": "total_nuclei", "value": total, "unit": "count"},
        {"name": "neoplastic_nuclei", "value": neoplastic, "unit": "count"},
        {"name": "inflammatory_nuclei", "value": inflammatory, "unit": "count"},
        {"name": "connective_nuclei", "value": connective, "unit": "count"},
        {"name": "necrotic_nuclei", "value": necrotic, "unit": "count"},
        {"name": "non_neoplastic_epithelial_nuclei", "value": non_neoplastic, "unit": "count"},
    ]
    if density is not None:
        measurements.append({"name": "nuclear_density", "value": float(density), "unit": "nuclei/mm2"})

    return standardize_finding(
        finding_id=f"HVN-{row.get('id')}",
        modality="Pathology",
        source_model=row.get("model_name") or "HoVer-Net FAST",
        model_version=row.get("model_version") or "",
        finding_type="nuclei_quantitation",
        label="HoVer-Net nuclei summary",
        source_image_id=str(row["slide_id"]) if row.get("slide_id") is not None else None,
        slide_id=row.get("slide_id"),
        case_id=row.get("case_id"),
        review_status="Accepted" if report_eligible else "Unreviewed",
        score_calibration_status="uncalibrated",
        report_eligible=report_eligible,
        provenance={
            "source_kind": "ai_analyses",
            "source_analysis_id": row.get("id"),
            "feature_code": "HOVERNET",
            "roi": {
                "x": row.get("roi_x"),
                "y": row.get("roi_y"),
                "width": row.get("roi_width"),
                "height": row.get("roi_height"),
            },
        },
        measurements=measurements,
        narrative_facts={
            "total_nuclei": total,
            "neoplastic_nuclei": neoplastic,
            "inflammatory_nuclei": inflammatory,
            "connective_nuclei": connective,
            "necrotic_nuclei": necrotic,
            "non_neoplastic_epithelial_nuclei": non_neoplastic,
            "nuclear_density_per_mm2": density,
            "slide_label": row.get("slide_label"),
        },
    )
