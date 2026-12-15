"""Collect case reporting inputs from existing VISTA tables/services."""

from __future__ import annotations

from contextlib import closing
from typing import Optional

from app.services.ai.ai_case_intelligence import list_report_evidence_catalog
from app.services.ai_report.report_intelligence.adapters import ADAPTERS_BY_FEATURE, adapt_evidence_finding
from app.services.ai_report.report_intelligence.adapters.camelyon import adapt_camelyon_analysis
from app.services.ai_report.report_intelligence.adapters.grandqc import adapt_grandqc_analysis
from app.services.ai_report.report_intelligence.adapters.hovernet import adapt_hovernet_analysis
from app.services.ai_report.report_intelligence.adapters.kongnet import adapt_kongnet_analysis


def _feature_code_for_row(row: dict) -> str:
    summary = row.get("summary_json")
    if isinstance(summary, str) and "CAMELYON" in summary.upper():
        return "CAMELYON_TUMOR_DETECTION"
    model = (row.get("model_name") or "").lower()
    if "kong" in model or "mitotic" in model:
        return "MITOTIC_DETECTION"
    if "camelyon" in model:
        return "CAMELYON_TUMOR_DETECTION"
    return "HOVERNET"


def collect_case_report_context(
    connect_func,
    case_id: int,
    *,
    finding_ids: Optional[list[int]] = None,
    fusion_group_ids: Optional[list[int]] = None,
) -> dict:
    """Gather patient/case metadata, verified evidence, and quantitative analyses."""
    catalog = list_report_evidence_catalog(connect_func, case_id)
    finding_map = {int(f["id"]): f for f in catalog["findings"]}
    group_map = {int(g["id"]): g for g in catalog["fusion_groups"]}

    if finding_ids is None and fusion_group_ids is None:
        selected_findings = list(catalog["findings"])
        selected_groups = [g for g in catalog["fusion_groups"] if g.get("selectable")]
    else:
        selected_findings = []
        for fid in finding_ids or []:
            item = finding_map.get(int(fid))
            if not item:
                raise ValueError(f"Finding #{fid} is not a verified Evidence Map item for this case")
            selected_findings.append(item)
        selected_groups = []
        for gid in fusion_group_ids or []:
            group = group_map.get(int(gid))
            if not group:
                raise ValueError(f"Fusion group #{gid} was not found for this case")
            if not group.get("selectable"):
                raise ValueError(
                    f"Fusion group #{gid} is not eligible: all non-QC participants must be Accepted or Corrected"
                )
            selected_groups.append(group)

    with closing(connect_func()) as db:
        case_row = db.execute(
            """
            SELECT c.id, c.case_id, c.patient_id, c.specimen_type, c.description, c.status, c.reviewer,
                   p.display_label AS patient_name, p.patient_identifier, p.medical_record_number
            FROM dbo.cases c
            LEFT JOIN dbo.patients p ON p.id = c.patient_id
            WHERE c.id = ?
            """,
            (case_id,),
        ).fetchone()
        if not case_row:
            raise LookupError(f"Case #{case_id} not found")

        slides = db.execute(
            """
            SELECT id, label, stain, file_type, qc_status
            FROM dbo.slides
            WHERE case_id = ?
            ORDER BY id
            """,
            (case_id,),
        ).fetchall()

        analyses = db.execute(
            """
            SELECT a.*, s.label AS slide_label
            FROM dbo.ai_analyses a
            JOIN dbo.slides s ON s.id = a.slide_id
            WHERE a.case_id = ? AND a.status = 'Completed'
            ORDER BY a.id
            """,
            (case_id,),
        ).fetchall()

        qc_rows = []
        try:
            qc_rows = db.execute(
                """
                SELECT q.*, s.label AS slide_label, s.case_id
                FROM dbo.qc_analyses q
                JOIN dbo.slides s ON s.id = q.slide_id
                WHERE s.case_id = ? AND q.status = 'Completed'
                ORDER BY q.id
                """,
                (case_id,),
            ).fetchall()
        except Exception:
            qc_rows = []

    verified_analysis_ids = {
        int(item["source_analysis_id"])
        for item in selected_findings
        if item.get("source_kind") == "ai_analyses" and item.get("source_analysis_id") is not None
    }

    standardized = [adapt_evidence_finding(item) for item in selected_findings]
    quantitative = []
    for row in analyses:
        payload = dict(row)
        feature = _feature_code_for_row(payload)
        eligible = int(payload["id"]) in verified_analysis_ids
        if feature == "HOVERNET":
            quantitative.append(adapt_hovernet_analysis(payload, report_eligible=eligible))
        elif feature == "MITOTIC_DETECTION":
            quantitative.append(adapt_kongnet_analysis(payload, report_eligible=eligible))
        elif feature == "CAMELYON_TUMOR_DETECTION":
            quantitative.append(adapt_camelyon_analysis(payload, report_eligible=eligible))
        elif feature in ADAPTERS_BY_FEATURE:
            quantitative.append(ADAPTERS_BY_FEATURE[feature](payload, report_eligible=eligible))

    for row in qc_rows:
        payload = dict(row)
        eligible = any(
            item.get("source_kind") == "qc_analyses" and int(item.get("source_analysis_id") or 0) == int(payload["id"])
            for item in selected_findings
        )
        quantitative.append(adapt_grandqc_analysis(payload, report_eligible=eligible))

    return {
        "case": dict(case_row),
        "slides": [dict(s) for s in slides],
        "catalog": catalog,
        "selected_findings": selected_findings,
        "selected_fusion_groups": selected_groups,
        "standardized_findings": standardized,
        "quantitative_findings": quantitative,
        "disclaimer": (
            "Research-use output only. Values are limited to stored analyses and pathologist-verified "
            "Evidence Map findings. Uncalibrated scores are not clinical probabilities or diagnoses."
        ),
    }
