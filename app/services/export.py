"""Shared PDF export builders used by patient and report download endpoints."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from fpdf import FPDF


def _pdf_text(value: Any) -> str:
    return str(value or "").replace("\r\n", "\n").encode("latin-1", "replace").decode("latin-1")


def _format_pdf_date(value: Any, date_only: bool = False) -> str:
    if value in (None, ""):
        return "Not recorded"
    if isinstance(value, datetime):
        return value.strftime("%b %d, %Y %H:%M") if not date_only else value.strftime("%b %d, %Y")
    if isinstance(value, date):
        return value.strftime("%b %d, %Y")
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.strftime("%b %d, %Y %H:%M") if not date_only else parsed.strftime("%b %d, %Y")
    except ValueError:
        return text


def _format_report_date(value: Any) -> str:
    if not value:
        return "Not recorded"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return _pdf_text(value)
    return value.strftime("%d %b %Y")


def _format_history_values(value: Any) -> str:
    if value in (None, "", [], {}):
        return "None recorded"
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if str(item).strip()]
        return ", ".join(parts) if parts else "None recorded"
    if isinstance(value, dict):
        parts = [f"{key}: {val}" for key, val in value.items() if val not in (None, "")]
        return "; ".join(parts) if parts else "None recorded"
    return str(value)


def _patient_age(date_of_birth: Any, at_date: Any = None) -> str:
    if not isinstance(date_of_birth, date):
        return "Not recorded"
    reference = (at_date.date() if isinstance(at_date, datetime) else at_date) or date.today()
    return str(
        reference.year
        - date_of_birth.year
        - ((reference.month, reference.day) < (date_of_birth.month, date_of_birth.day))
    )


def _build_patient_pdf(data: dict, exported_by: str) -> bytes:
    patient = data.get("patient") or {}
    summary = data.get("summary") or {}
    medical = data.get("medical_history") or {}
    history = medical.get("history") or {}
    cases = data.get("case_history") or data.get("recent_cases") or []
    reports = data.get("reports") or []
    slides = data.get("slides") or []
    tests = data.get("test_history") or []
    notes = data.get("clinical_notes") or []

    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(12, 12, 12)
    pdf.add_page()
    page_width = pdf.w - pdf.l_margin - pdf.r_margin
    light_blue = (228, 239, 248)
    medium_blue = (47, 111, 162)
    dark_blue = (19, 60, 104)
    border_blue = (159, 191, 218)

    def line_break(height=4):
        pdf.ln(height)

    def section(title, content, emphasized=False):
        if pdf.get_y() > 250:
            pdf.add_page()
        pdf.set_fill_color(*(medium_blue if emphasized else light_blue))
        pdf.set_text_color(*(255, 255, 255) if emphasized else dark_blue)
        pdf.set_draw_color(*border_blue)
        pdf.set_font("helvetica", "B", 10.5)
        pdf.cell(page_width, 7, _pdf_text(title), border=1, ln=True, fill=True)
        start_y = pdf.get_y()
        pdf.set_text_color(48, 68, 88)
        pdf.set_font("helvetica", "", 9.5)
        pdf.multi_cell(page_width, 5, _pdf_text(content or "Not recorded."), border=0)
        end_y = pdf.get_y()
        pdf.rect(pdf.l_margin, start_y, page_width, max(11, end_y - start_y), style="D")
        if end_y - start_y < 11:
            pdf.set_y(start_y + 11)
        line_break(3)

    def kv_block(title, rows):
        if pdf.get_y() > 245:
            pdf.add_page()
        pdf.set_fill_color(*light_blue)
        pdf.set_text_color(*dark_blue)
        pdf.set_draw_color(*border_blue)
        pdf.set_font("helvetica", "B", 10.5)
        pdf.cell(page_width, 7, _pdf_text(title), border=1, ln=True, fill=True)
        top = pdf.get_y()
        pdf.set_font("helvetica", "", 8.5)
        for index, (label, value) in enumerate(rows):
            y = top + index * 6.5
            pdf.set_xy(pdf.l_margin + 4, y)
            pdf.set_text_color(100, 125, 151)
            pdf.cell(42, 5, f"{label}:")
            pdf.set_text_color(48, 68, 88)
            pdf.set_font("helvetica", "B", 8.5)
            pdf.cell(page_width - 50, 5, _pdf_text(value or "Not recorded"))
            pdf.set_font("helvetica", "", 8.5)
        height = max(11, len(rows) * 6.5 + 2)
        pdf.rect(pdf.l_margin, top, page_width, height, style="D")
        pdf.set_y(top + height + 3)

    pdf.set_text_color(*dark_blue)
    pdf.set_font("helvetica", "B", 18)
    pdf.cell(page_width, 10, "Patient Profile Export", ln=True)
    pdf.set_font("helvetica", "", 9)
    pdf.set_text_color(100, 125, 151)
    pdf.cell(page_width, 5, "Digital Pathology Image Management System", ln=True)
    pdf.cell(page_width, 5, f"Exported {_format_pdf_date(datetime.now(timezone.utc))} by {_pdf_text(exported_by)}", ln=True)
    line_break(4)

    age = patient.get("age")
    dob_text = _format_pdf_date(patient.get("date_of_birth"), date_only=True)
    if age is not None:
        dob_text = f"{dob_text} ({age} years)"

    kv_block("Patient", [
        ("ID", patient.get("id")),
        ("Display label", patient.get("display_label")),
        ("Patient identifier", patient.get("patient_identifier")),
        ("First name", patient.get("first_name")),
        ("Last name", patient.get("last_name")),
        ("CNIC", patient.get("cnic")),
        ("Date of birth", dob_text),
        ("Sex", patient.get("sex")),
        ("Blood group", patient.get("blood_group")),
        ("Phone", patient.get("phone")),
        ("Address", patient.get("address")),
        ("Status", patient.get("status")),
        ("Created by", patient.get("created_by")),
        ("Created at", _format_pdf_date(patient.get("created_at"))),
        ("Updated by", patient.get("updated_by")),
        ("Updated at", _format_pdf_date(patient.get("updated_at"))),
    ])
    kv_block("Summary metrics", [
        ("Total patient cases", summary.get("total_cases", 0)),
        ("Completed cases", summary.get("completed_cases", 0)),
        ("Finalized reports", summary.get("total_finalized_reports", 0)),
        ("Digital slides", summary.get("total_slides", 0)),
        ("Ordered tests", summary.get("total_tests", 0)),
    ])

    history_lines = [
        f"Allergies: {_format_history_values(history.get('allergies'))}",
        f"Chronic conditions: {_format_history_values(history.get('chronicConditions'))}",
        f"Previous surgeries: {_format_history_values(history.get('surgicalHistory'))}",
        f"Current medications: {_format_history_values(history.get('medications'))}",
        f"Family history: {_format_history_values(history.get('familyHistory'))}",
        f"Revision: {medical.get('revision_number', 0)}",
    ]
    section("Important medical history", "\n".join(history_lines))

    if cases:
        case_lines = []
        for item in cases:
            dims = ""
            if item.get("width") and item.get("height"):
                dims = f" | {item.get('width')}x{item.get('height')}"
            size = f" | {item.get('file_size')} bytes" if item.get("file_size") not in (None, "") else ""
            case_lines.append(
                f"{item.get('case_id') or item.get('id')} - {item.get('status') or 'Unknown'}"
                f" | {item.get('description') or 'No description'}"
                f" | File: {item.get('filename') or '—'}"
                f" | {item.get('file_type') or '—'} / {item.get('format') or '—'}"
                f"{dims}{size}"
                f" | Reviewer: {item.get('reviewer') or '—'}"
                f" | Created by {item.get('created_by') or '—'} on {_format_pdf_date(item.get('created_at'))}"
            )
        section("Cases", "\n".join(case_lines))
    else:
        section("Cases", "No cases linked to this patient.")

    if tests:
        test_lines = [
            f"Patient {item.get('patient_identifier') or item.get('patient_id') or '—'}"
            f" | Case {item.get('case_number') or item.get('case_id') or '—'}"
            f" | {item.get('test_name') or item.get('test_identifier') or 'Unnamed test'}"
            f" | Ordered {_format_pdf_date(item.get('order_date') or item.get('created_at'))}"
            f" | By {item.get('created_by') or '—'}"
            f" | Updated {_format_pdf_date(item.get('updated_at') or item.get('created_at'))}"
            for item in tests
        ]
        section("Test history", "\n".join(test_lines))

    if reports:
        report_lines = [
            f"Report #{item.get('id')} (v{item.get('version')}) - {item.get('status') or 'Unknown'}"
            f" | Case {item.get('case_number') or item.get('case_id')}"
            f" | {_format_pdf_date(item.get('finalized_at') or item.get('created_at'))}"
            for item in reports
        ]
        section("Reports", "\n".join(report_lines))

    if slides:
        slide_lines = [
            f"Slide #{item.get('id')}: {item.get('label') or 'Unlabeled'}"
            f" | Case {item.get('case_number') or item.get('case_id') or '—'}"
            f" | {item.get('stain') or 'Stain N/A'}"
            f" | {item.get('file_type') or item.get('format') or 'File'}"
            f" | QC: {item.get('qc_status') or 'N/A'}"
            for item in slides
        ]
        section("Digital slides", "\n".join(slide_lines))

    if notes:
        note_lines = [
            f"{_format_pdf_date(item.get('created_at'))}: {item.get('note_text') or item.get('content') or item.get('body') or 'Note'}"
            for item in notes
        ]
        section("Clinical notes", "\n".join(note_lines))

    pdf.set_draw_color(*dark_blue)
    pdf.line(pdf.l_margin, pdf.get_y() + 2, pdf.l_margin + page_width, pdf.get_y() + 2)
    pdf.ln(5)
    pdf.set_font("helvetica", "I", 7.5)
    pdf.set_text_color(75, 95, 115)
    pdf.cell(page_width, 5, "Confidential Medical Record - Intended for authorized clinical use only.")
    return bytes(pdf.output())


def _build_report_pdf(payload: dict) -> tuple[bytes, str]:
    report = payload["report"]
    case = payload["case"]
    specimens = payload.get("specimens") or []
    slides = payload.get("slides") or []
    findings = payload.get("findings") or []

    pdf = FPDF(format="A4", unit="mm")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(12, 12, 12)
    pdf.add_page()
    page_width = pdf.w - pdf.l_margin - pdf.r_margin
    light_blue = (228, 239, 248)
    medium_blue = (47, 111, 162)
    dark_blue = (19, 60, 104)
    border_blue = (159, 191, 218)

    def line_break(height=4):
        pdf.ln(height)

    def section(title, content, emphasized=False):
        if pdf.get_y() > 250:
            pdf.add_page()
        pdf.set_fill_color(*(medium_blue if emphasized else light_blue))
        pdf.set_text_color(*(255, 255, 255) if emphasized else dark_blue)
        pdf.set_draw_color(*border_blue)
        pdf.set_font("helvetica", "B", 10.5)
        pdf.cell(page_width, 7, _pdf_text(title), border=1, ln=True, fill=True)
        start_y = pdf.get_y()
        pdf.set_text_color(48, 68, 88)
        pdf.set_font("helvetica", "", 9.5)
        pdf.multi_cell(page_width, 5, _pdf_text(content or "Not recorded."), border=0)
        end_y = pdf.get_y()
        pdf.rect(pdf.l_margin, start_y, page_width, max(11, end_y - start_y), style="D")
        if end_y - start_y < 11:
            pdf.set_y(start_y + 11)
        line_break(3)

    pdf.set_text_color(*dark_blue)
    pdf.set_font("helvetica", "B", 19)
    pdf.cell(68, 12, "HELLO LICA", ln=0)
    pdf.set_font("helvetica", "", 8)
    pdf.set_xy(pdf.l_margin, pdf.get_y() + 8)
    pdf.cell(68, 5, "Digital Pathology Laboratory")
    pdf.set_xy(pdf.l_margin + 74, 13)
    pdf.set_font("helvetica", "B", 16)
    pdf.cell(76, 9, "Surgical Pathology Report", align="C")
    pdf.set_xy(pdf.l_margin + 74, 23)
    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(100, 125, 151)
    pdf.cell(76, 5, "Precision Pathology | Digital Intelligence | Better Care", align="C")
    pdf.set_text_color(48, 68, 88)
    header_details_x = pdf.l_margin + 132
    pdf.set_xy(header_details_x, 12)
    pdf.set_font("helvetica", "", 8.5)
    report_number = f"REP-{datetime.now(timezone.utc).year}-{report['id']:04d}"
    header_rows = (
        ("Report No.", report_number),
        ("Case No.", case["case_id"]),
        ("Report Date", _format_report_date(report["finalized_at"] or report["created_at"])),
        ("Status", report["status"]),
    )
    for label, value in header_rows:
        pdf.cell(20, 5, f"{label}:")
        pdf.set_font("helvetica", "B", 8.5)
        pdf.cell(34, 5, _pdf_text(value), ln=True)
        pdf.set_x(header_details_x)
        pdf.set_font("helvetica", "", 8.5)
    pdf.set_y(39)

    pdf.set_fill_color(*light_blue)
    pdf.set_text_color(*dark_blue)
    pdf.set_font("helvetica", "B", 10.5)
    pdf.cell(page_width, 7, "Patient / Case Information", border=1, ln=True, fill=True)
    info_top = pdf.get_y()
    left_x = pdf.l_margin
    mid_x = left_x + (page_width / 2)
    report_date = report["finalized_at"] or report["created_at"]
    left_rows = (
        ("Patient Name", case["patient_name"] or "Not recorded"),
        ("Patient ID / MRN", case["patient_identifier"] or case["medical_record_number"] or "Not recorded"),
        ("Age / Sex", f"{_patient_age(case['date_of_birth'], report_date)} years / {case['sex'] or 'Not recorded'}"),
        ("Accession No.", case["accession_number"] or case["case_id"]),
    )
    right_rows = (
        ("Specimen Type", ", ".join(str(s["specimen_type"]) for s in specimens if s["specimen_type"]) or "Not recorded"),
        ("Collection Date", _format_report_date(case["accession_created_at"] or case["created_at"])),
        ("Reported Date", _format_report_date(report["finalized_at"] or report["created_at"])),
        ("Pathologist", report["reviewer_name"] or case["reviewer"] or "Not assigned"),
    )
    pdf.set_font("helvetica", "", 8.5)
    for index in range(4):
        y = info_top + index * 6.5
        pdf.set_xy(left_x + 4, y)
        pdf.set_font("helvetica", "", 8.5)
        pdf.cell(32, 5, f"{left_rows[index][0]}:")
        pdf.set_font("helvetica", "B", 8.5)
        pdf.cell(55, 5, _pdf_text(left_rows[index][1]))
        pdf.set_xy(mid_x + 4, y)
        pdf.set_font("helvetica", "", 8.5)
        pdf.cell(30, 5, f"{right_rows[index][0]}:")
        pdf.set_font("helvetica", "B", 8.5)
        pdf.cell(55, 5, _pdf_text(right_rows[index][1]))
    pdf.set_draw_color(*border_blue)
    pdf.rect(left_x, info_top, page_width, 29, style="D")
    pdf.line(mid_x, info_top, mid_x, info_top + 29)
    pdf.set_y(info_top + 33)

    specimen_text = report["specimen_clinical"] or "\n".join(
        filter(None, [f"{item['specimen_code']}: {item['description'] or item['specimen_type'] or ''}" for item in specimens])
    )
    section("Clinical History / Specimen Submitted", specimen_text)
    slide_lines = []
    for slide in slides:
        details = f": {slide['specimen_description']}" if slide["specimen_description"] else ""
        slide_lines.append(f"{slide['label']} - {slide['stain'] or 'Stain not recorded'}{details}")
    section("Digital Slides Reviewed", "\n".join(slide_lines) or "No digital slides linked to this case.")
    section("Gross Description", report["gross_description"])
    section("Microscopic Description", report["microscopic_findings"])
    section("Final Diagnosis", report["diagnosis"], emphasized=True)
    section("Special Studies / IHC / Biomarkers", report["comments"])

    if findings:
        finding_text = []
        for index, finding in enumerate(findings, 1):
            links = []
            if finding["slide_id"]:
                links.append(f"Slide: {finding['slide_label'] or finding['slide_id']}")
            if finding["annotation_id"]:
                source = f" ({finding['annotation_source_type']})" if finding["annotation_source_type"] else ""
                links.append(f"Annotation: {finding['annotation_label'] or finding['annotation_id']}{source}")
            suffix = f" [{'; '.join(links)}]" if links else ""
            finding_text.append(f"{index}. {finding['text'] or 'Finding not described.'}{suffix}")
        section("Linked Findings and Supporting Annotations", "\n".join(finding_text))

    ai_summary = "No AI-assisted annotations were linked to this report."
    ai_labels = [
        f["annotation_label"]
        for f in findings
        if f["annotation_source_type"] and "ai" in f["annotation_source_type"].lower() and f["annotation_label"]
    ]
    if ai_labels:
        ai_summary = (
            f"AI-assisted annotations included: {', '.join(ai_labels)}. "
            "These findings are supportive and require pathologist review and clinical correlation."
        )
    section("AI-Assisted Review Summary", ai_summary)

    pdf.set_draw_color(*dark_blue)
    pdf.line(pdf.l_margin, pdf.get_y() + 2, pdf.l_margin + page_width, pdf.get_y() + 2)
    pdf.ln(5)
    pdf.set_font("helvetica", "B", 10)
    pdf.set_text_color(*dark_blue)
    pdf.cell(page_width, 6, "Report Sign-off", ln=True)
    pdf.set_font("helvetica", "", 8.5)
    pdf.cell(page_width / 2, 6, f"Reviewing Pathologist: {_pdf_text(report['reviewer_name'] or case['reviewer'] or 'Not assigned')}")
    pdf.cell(page_width / 2, 6, f"Verification status: {_pdf_text(report['status'])}", ln=True)
    pdf.set_font("helvetica", "I", 7.5)
    pdf.set_text_color(75, 95, 115)
    pdf.cell(page_width, 5, "Confidential Medical Record - Intended for authorized clinical use only.")

    filename = f"report_{case['case_id']}_v{report['version']}.pdf"
    return bytes(pdf.output()), filename


def export(kind: str, payload: dict, *, exported_by: str = "", filename: str | None = None) -> tuple[bytes, str]:
    """Build a PDF for an export button action.

    Returns ``(pdf_bytes, download_filename)``.
    """
    kind = str(kind or "").strip().lower()
    if kind == "patient":
        patient = (payload.get("patient") or {})
        identifier = patient.get("patient_identifier") or f"patient_{patient.get('id') or 'export'}"
        safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(identifier))
        return _build_patient_pdf(payload, exported_by), filename or f"{safe_name}_profile.pdf"
    if kind == "report":
        pdf_bytes, default_name = _build_report_pdf(payload)
        return pdf_bytes, filename or default_name
    raise ValueError(f"Unsupported export kind: {kind}")
