"""Orchestrate collection → narrative → validation for report drafts."""

from __future__ import annotations

from typing import Optional

from app.services.ai_report.report_intelligence.collector import collect_case_report_context
from app.services.ai_report.report_intelligence.narrative_generator import generate_microscopic_narrative
from app.services.ai_report.report_intelligence.validator import validate_draft_payload


def build_report_context(
    connect_func,
    case_id: int,
    *,
    finding_ids: Optional[list[int]] = None,
    fusion_group_ids: Optional[list[int]] = None,
) -> dict:
    return collect_case_report_context(
        connect_func,
        case_id,
        finding_ids=finding_ids,
        fusion_group_ids=fusion_group_ids,
    )


def generate_structured_draft(
    connect_func,
    case_id: int,
    *,
    finding_ids: Optional[list[int]] = None,
    fusion_group_ids: Optional[list[int]] = None,
) -> dict:
    context = build_report_context(
        connect_func,
        case_id,
        finding_ids=finding_ids,
        fusion_group_ids=fusion_group_ids,
    )
    selected_findings = context["selected_findings"]
    selected_groups = context["selected_fusion_groups"]
    if not selected_findings and not selected_groups:
        raise LookupError(
            "No verified findings or selectable fusion groups were provided for the report draft"
        )

    draft_text = generate_microscopic_narrative(
        standardized_findings=context["standardized_findings"],
        quantitative_findings=context["quantitative_findings"],
        fusion_groups=selected_groups,
    )
    payload = {
        "microscopic_findings": draft_text[:8000],
        "result_count": len(selected_findings) + len(selected_groups),
        "finding_count": len(selected_findings),
        "fusion_group_count": len(selected_groups),
        "quantitative_count": len([q for q in context["quantitative_findings"] if q.get("report_eligible")]),
        "disclaimer": context["disclaimer"],
        "source": "report_intelligence_engine",
        "review_required": True,
        "selected_finding_ids": [int(f["id"]) for f in selected_findings],
        "selected_fusion_group_ids": [int(g["id"]) for g in selected_groups],
        "standardized_findings": context["standardized_findings"],
        "quantitative_findings": [
            q for q in context["quantitative_findings"] if q.get("report_eligible")
        ],
        "case": {
            "id": context["case"].get("id"),
            "case_id": context["case"].get("case_id"),
            "patient_name": context["case"].get("patient_name"),
            "specimen_type": context["case"].get("specimen_type"),
        },
    }
    payload["validation"] = validate_draft_payload(payload)
    return payload
