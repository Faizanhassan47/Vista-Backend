"""Lightweight validation for automated report drafts."""

from __future__ import annotations


def validate_draft_payload(payload: dict) -> dict:
    warnings = []
    errors = []

    if not payload.get("microscopic_findings"):
        errors.append("Draft text is empty.")
    if not payload.get("selected_finding_ids") and not payload.get("selected_fusion_group_ids"):
        warnings.append("No verified findings or fusion groups were selected.")
    if payload.get("review_required") is not True:
        errors.append("Draft must require clinical review.")
    if "not a diagnosis" not in str(payload.get("disclaimer") or payload.get("microscopic_findings") or "").lower():
        warnings.append("Draft disclaimer should state that content is not a diagnosis.")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "check_count": len(errors) + len(warnings),
    }
