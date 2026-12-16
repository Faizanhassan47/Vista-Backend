"""Build surgical-pathology report draft text from completed AI analyses."""

from __future__ import annotations

from contextlib import closing
import json
from typing import Any


DISCLAIMER = (
    "Research-use AI output only. Model scores are uncalibrated and this draft is not a diagnosis. "
    "Pathologist review and sign-out are required before clinical use."
)


def _json_obj(value: Any) -> dict:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def _pct(part: int | float | None, total: int | float | None) -> str:
    try:
        part_n = float(part or 0)
        total_n = float(total or 0)
    except (TypeError, ValueError):
        return "—"
    if total_n <= 0:
        return "—"
    return f"{(part_n / total_n) * 100:.1f}%"


def _format_hovernet_block(row: dict, summary: dict) -> list[str]:
    total = int(row.get("total_nuclei") or summary.get("total_nuclei") or 0)
    lines = [
        f"Nuclear classification summary (total nuclei: {total})",
        (
            f"- Neoplastic: {row.get('neoplastic_count') or 0} ({_pct(row.get('neoplastic_count'), total)})"
        ),
        (
            f"- Inflammatory: {row.get('inflammatory_count') or 0} ({_pct(row.get('inflammatory_count'), total)})"
        ),
        (
            f"- Connective: {row.get('connective_count') or 0} ({_pct(row.get('connective_count'), total)})"
        ),
        (
            f"- Necrotic: {row.get('necrotic_count') or 0} ({_pct(row.get('necrotic_count'), total)})"
        ),
        (
            f"- Non-neoplastic: {row.get('non_neoplastic_count') or 0} ({_pct(row.get('non_neoplastic_count'), total)})"
        ),
    ]
    type_summary = summary.get("type_summary") or {}
    if isinstance(type_summary, dict) and type_summary:
        lines.append("Type breakdown:")
        for name, item in type_summary.items():
            if isinstance(item, dict):
                count = item.get("count", item.get("n", "—"))
                lines.append(f"- {name}: {count}")
            else:
                lines.append(f"- {name}: {item}")
    density = row.get("nuclear_density")
    if density is not None:
        lines.append(f"Nuclear density: {density}")
    confidence = row.get("avg_confidence")
    if confidence is not None:
        lines.append(f"Average uncalibrated confidence: {float(confidence):.3f}")
    return lines


def _format_kongnet_block(row: dict, summary: dict) -> list[str]:
    nested = summary.get("summary") if isinstance(summary.get("summary"), dict) else summary
    candidates = (
        nested.get("candidate_count")
        if isinstance(nested, dict)
        else None
    )
    if candidates is None:
        candidates = row.get("total_nuclei") or 0
    lines = [
        f"Mitotic figure detection summary (candidate count: {candidates})",
    ]
    if isinstance(nested, dict):
        if nested.get("candidate_density_per_mm2") is not None:
            lines.append(f"- Candidate density: {nested.get('candidate_density_per_mm2')} / mm²")
        if nested.get("mean_score") is not None:
            lines.append(f"- Mean uncalibrated score: {float(nested['mean_score']):.3f}")
        if nested.get("max_score") is not None:
            lines.append(f"- Max uncalibrated score: {float(nested['max_score']):.3f}")
        if nested.get("threshold") is not None:
            lines.append(f"- Detection threshold: {nested.get('threshold')}")
    return lines


def _format_generic_block(row: dict, summary: dict) -> list[str]:
    lines = []
    total = row.get("total_nuclei")
    if total not in (None, 0):
        lines.append(f"Reported objects / nuclei: {total}")
    for key in ("neoplastic_count", "inflammatory_count", "connective_count", "necrotic_count", "non_neoplastic_count"):
        value = row.get(key)
        if value not in (None, 0):
            lines.append(f"- {key.replace('_', ' ')}: {value}")
    if row.get("avg_confidence") is not None:
        lines.append(f"Average uncalibrated confidence: {float(row['avg_confidence']):.3f}")
    if summary:
        # Keep a short machine-readable hint without dumping huge payloads.
        compact = {k: summary[k] for k in list(summary)[:8] if not str(k).endswith("_json")}
        if compact:
            lines.append(f"Summary keys: {', '.join(str(k) for k in compact.keys())}")
    if not lines:
        lines.append("Completed analysis recorded; open the AI panel for full numerical detail.")
    return lines


def _analysis_body(row: dict) -> list[str]:
    summary = _json_obj(row.get("summary_json"))
    model = str(row.get("model_name") or "AI model")
    lower = model.lower()
    if "hover" in lower or summary.get("type_summary") or row.get("neoplastic_count"):
        if "kong" not in lower:
            return _format_hovernet_block(row, summary)
    if "kong" in lower or "mitotic" in lower or (isinstance(summary.get("summary"), dict) and "candidate_count" in (summary.get("summary") or {})):
        return _format_kongnet_block(row, summary)
    if summary.get("candidate_count") is not None or (summary.get("summary") or {}).get("candidate_count") is not None:
        return _format_kongnet_block(row, summary)
    return _format_generic_block(row, summary)


def _suggested_diagnosis(rows: list[dict]) -> str:
    if not rows:
        return ""
    hints = []
    for row in rows:
        model = row.get("model_name") or "AI model"
        total = int(row.get("total_nuclei") or 0)
        neoplastic = int(row.get("neoplastic_count") or 0)
        summary = _json_obj(row.get("summary_json"))
        nested = summary.get("summary") if isinstance(summary.get("summary"), dict) else summary
        if "kong" in str(model).lower() or (isinstance(nested, dict) and nested.get("candidate_count") is not None):
            count = nested.get("candidate_count") if isinstance(nested, dict) else total
            hints.append(
                f"Mitotic candidate activity suggested by {model}: {count} candidate(s) detected in analysed ROI (uncalibrated)."
            )
        elif total > 0 and neoplastic > 0:
            hints.append(
                f"Nuclear pattern suggested by {model}: neoplastic fraction {_pct(neoplastic, total)} "
                f"({neoplastic}/{total}) in analysed ROI (uncalibrated)."
            )
        else:
            hints.append(f"AI-assisted pattern review suggested from {model} (see microscopic draft).")
    hints.append("Provisional AI-assisted suggestion only — replace with pathologist final diagnosis.")
    return "\n".join(hints)[:4000]


def _fmt_date(value: Any) -> str:
    if value in (None, ""):
        return ""
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _build_specimen_clinical(case_row: dict, specimens: list[dict], slides: list[dict]) -> str:
    """Draft Clinical History / Specimen Submitted from case, patient and specimen records."""
    lines: list[str] = []
    patient_name = (case_row.get("patient_name") or "").strip()
    patient_id = (
        case_row.get("patient_identifier")
        or case_row.get("medical_record_number")
        or case_row.get("patient_id")
        or ""
    )
    if patient_name or patient_id:
        lines.append(
            f"Patient: {patient_name or 'Not recorded'}"
            + (f" (ID/MRN: {patient_id})" if patient_id else "")
        )
    sex = (case_row.get("sex") or "").strip()
    dob = _fmt_date(case_row.get("date_of_birth"))
    if sex or dob:
        lines.append(
            "Demographics: "
            + ", ".join(part for part in [f"Sex {sex}" if sex else "", f"DOB {dob}" if dob else ""] if part)
        )
    accession = (case_row.get("accession_number") or case_row.get("case_id") or "").strip()
    if accession:
        lines.append(f"Accession / case: {accession}")
    created = _fmt_date(case_row.get("accession_created_at") or case_row.get("created_at"))
    if created:
        lines.append(f"Received / collected: {created}")

    specimen_type = (case_row.get("specimen_type") or "").strip()
    description = (case_row.get("description") or "").strip()
    if specimen_type:
        lines.append(f"Specimen type: {specimen_type}")
    if description and description.casefold() != specimen_type.casefold():
        lines.append(f"Clinical / case notes: {description}")

    if specimens:
        lines.append("Specimens submitted:")
        for item in specimens:
            code = (item.get("specimen_code") or "").strip()
            stype = (item.get("specimen_type") or "").strip()
            sdesc = (item.get("description") or "").strip()
            label = " / ".join(part for part in [code, stype] if part) or "Specimen"
            lines.append(f"- {label}" + (f": {sdesc}" if sdesc else ""))
    else:
        slide_notes = [
            (s.get("specimen_description") or "").strip()
            for s in slides
            if (s.get("specimen_description") or "").strip()
        ]
        if slide_notes:
            lines.append("Specimen notes from slides:")
            for note in slide_notes:
                lines.append(f"- {note}")

    if not lines:
        return (
            "Clinical history / specimen details were not recorded in the case record. "
            "Add history and specimen submitted text before finalizing."
        )
    lines.append("")
    lines.append(
        "AI-assisted draft from case demographics and accession data — verify and complete before sign-out."
    )
    return "\n".join(lines).strip()[:4000]


def _build_gross_description(case_row: dict, specimens: list[dict], slides: list[dict]) -> str:
    """Draft Gross Description from specimen and slide labels."""
    lines: list[str] = []
    specimen_type = (case_row.get("specimen_type") or "").strip()
    description = (case_row.get("description") or "").strip()
    if specimen_type:
        lines.append(f"Received: {specimen_type}.")
    elif description:
        lines.append(f"Received: {description}.")

    if specimens:
        for item in specimens:
            code = (item.get("specimen_code") or "").strip() or "Specimen"
            stype = (item.get("specimen_type") or "").strip()
            sdesc = (item.get("description") or "").strip()
            parts = [code]
            if stype:
                parts.append(stype)
            sentence = ", ".join(parts)
            if sdesc:
                sentence += f" — {sdesc}"
            lines.append(f"{sentence}.")
    else:
        for slide in slides:
            label = (slide.get("label") or f"Slide {slide.get('id')}").strip()
            stain = (slide.get("stain") or "").strip()
            sdesc = (slide.get("specimen_description") or "").strip()
            bit = label + (f" ({stain})" if stain else "")
            if sdesc:
                lines.append(f"{bit}: {sdesc}.")
            else:
                lines.append(f"{bit}: digitized slide reviewed; gross details not separately recorded.")

    if not lines:
        return (
            "Gross description was not recorded. Enter container/tissue gross findings before finalizing."
        )
    lines.append("")
    lines.append(
        "AI-assisted draft from specimen / slide metadata — replace with measured gross findings as needed."
    )
    return "\n".join(lines).strip()[:4000]


def build_ai_model_report_draft(connect_func, case_id: int) -> dict:
    """Create report field drafts from completed AI analyses for a case.

    Raises LookupError when no completed analyses exist.
    """
    with closing(connect_func()) as db:
        case_row = db.execute(
            """
            SELECT c.id, c.case_id, c.description, c.status, c.reviewer, c.created_at,
                   a.accession_number, a.created_at AS accession_created_at,
                   p.patient_identifier, p.medical_record_number, p.display_label AS patient_name,
                   p.date_of_birth, p.sex, p.id AS patient_id
            FROM cases c
            OUTER APPLY (
                SELECT TOP 1 ax.patient_id, ax.accession_number, ax.created_at
                FROM accessions ax WHERE ax.case_id = c.id ORDER BY ax.created_at DESC
            ) a
            LEFT JOIN patients p ON p.id = a.patient_id
            WHERE c.id = ?
            """,
            (case_id,),
        ).fetchone()
        if not case_row:
            raise LookupError(f"Case #{case_id} not found")
        case_row = dict(case_row)

        specimens = [
            dict(row)
            for row in db.execute(
                """
                SELECT s.specimen_code, s.specimen_type, s.description
                FROM accessions a
                JOIN specimens s ON s.accession_id = a.id
                WHERE a.case_id = ?
                ORDER BY s.created_at, s.id
                """,
                (case_id,),
            ).fetchall()
        ]
        # cases has no specimen_type column — use linked specimen when present
        if specimens and not (case_row.get("specimen_type") or "").strip():
            case_row["specimen_type"] = (specimens[0].get("specimen_type") or "").strip()
        if not (case_row.get("specimen_type") or "").strip():
            case_row["specimen_type"] = (case_row.get("description") or "").strip()
        slides = [
            dict(row)
            for row in db.execute(
                """
                SELECT id, label, stain, specimen_description, created_at
                FROM slides
                WHERE case_id = ?
                ORDER BY created_at, id
                """,
                (case_id,),
            ).fetchall()
        ]
        rows = [
            dict(row)
            for row in db.execute(
                """
                SELECT a.id, a.slide_id, a.case_id, a.model_name, a.model_version, a.status,
                       a.total_nuclei, a.neoplastic_count, a.inflammatory_count, a.connective_count,
                       a.necrotic_count, a.non_neoplastic_count, a.no_label_count,
                       a.nuclear_density, a.avg_confidence, a.summary_json, a.disclaimer,
                       a.created_at, a.completed_at,
                       s.label AS slide_label, s.stain
                FROM ai_analyses a
                LEFT JOIN slides s ON s.id = a.slide_id
                WHERE a.case_id = ? AND LOWER(CONVERT(VARCHAR(40), a.status)) = 'completed'
                ORDER BY a.id DESC
                """,
                (case_id,),
            ).fetchall()
        ]

    if not rows:
        raise LookupError(
            "No completed AI model results are available for this case. Run at least one AI model before adding an AI draft."
        )

    microscopic_lines = [
        "AI-ASSISTED MICROSCOPIC FINDINGS DRAFT",
        DISCLAIMER,
        "",
    ]
    for index, row in enumerate(rows, start=1):
        slide = row.get("slide_label") or f"Slide #{row.get('slide_id') or '—'}"
        stain = f" ({row['stain']})" if row.get("stain") else ""
        model = row.get("model_name") or "AI model"
        version = row.get("model_version") or ""
        microscopic_lines.append(f"{index}. {slide}{stain} — {model} {version}".strip())
        microscopic_lines.append(f"   Analysis #{row.get('id')} [{row.get('status')}]")
        for body_line in _analysis_body(row):
            microscopic_lines.append(f"   {body_line}")
        microscopic_lines.append("")

    comments_lines = [
        DISCLAIMER,
        "",
        "AI analyses included in this draft:",
    ]
    for row in rows:
        slide_ref = row.get("slide_label") or f"slide {row.get('slide_id')}"
        comments_lines.append(
            f"- Analysis #{row.get('id')}: {row.get('model_name') or 'AI model'} "
            f"{row.get('model_version') or ''} on {slide_ref}"
        )

    return {
        "specimen_clinical": _build_specimen_clinical(case_row, specimens, slides),
        "gross_description": _build_gross_description(case_row, specimens, slides),
        "microscopic_findings": "\n".join(microscopic_lines).strip()[:4000],
        "diagnosis": _suggested_diagnosis(rows),
        "comments": "\n".join(comments_lines).strip()[:4000],
        "result_count": len(rows),
        "analysis_ids": [row.get("id") for row in rows],
        "source": "ai_analyses",
        "review_required": True,
        "disclaimer": DISCLAIMER,
    }
