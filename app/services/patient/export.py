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


def _hex_to_rgb(value: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return fallback
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except ValueError:
        return fallback


def _font_style(weight: str | None) -> str:
    weight = str(weight or "normal").lower()
    if weight in {"bold", "b"}:
        return "B"
    if weight in {"italic", "i"}:
        return "I"
    if weight in {"bolditalic", "bi"}:
        return "BI"
    return ""


def _apply_font(pdf: FPDF, fonts: dict, key: str, defaults: dict) -> None:
    style_cfg = fonts.get(key) if isinstance(fonts.get(key), dict) else {}
    family = str(style_cfg.get("family") or defaults.get("family") or "helvetica").lower()
    if family not in {"helvetica", "times", "courier"}:
        family = "helvetica"
    size = float(style_cfg.get("size") or defaults.get("size") or 10)
    weight = _font_style(style_cfg.get("weight") or defaults.get("weight"))
    color = _hex_to_rgb(style_cfg.get("color") or defaults.get("color") or "#304458", (48, 68, 88))
    pdf.set_text_color(*color)
    pdf.set_font(family, weight, size)


def _write_template_logo(pdf: FPDF, logo: str | None, x: float, y: float, max_w: float = 28, max_h: float = 16) -> float:
    """Embed a data-URL logo when possible. Returns width used (0 if skipped)."""
    if not logo or not str(logo).startswith("data:image/"):
        return 0.0
    try:
        import base64
        import tempfile
        from pathlib import Path

        header, _, encoded = str(logo).partition(",")
        if not encoded:
            return 0.0
        raw = base64.b64decode(encoded)
        ext = ".png"
        if "jpeg" in header or "jpg" in header:
            ext = ".jpg"
        elif "svg" in header:
            # fpdf2 does not reliably embed SVG; skip gracefully.
            return 0.0
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as handle:
            handle.write(raw)
            path = Path(handle.name)
        pdf.image(str(path), x=x, y=y, w=max_w, h=max_h)
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass
        return max_w
    except Exception:
        return 0.0


def _build_report_pdf(payload: dict) -> tuple[bytes, str]:
    report = payload["report"]
    case = payload["case"]
    specimens = payload.get("specimens") or []
    slides = payload.get("slides") or []
    findings = payload.get("findings") or []
    try:
        from app.services.ai_report.report_templates import parse_template_json
        template = parse_template_json(payload.get("template") or payload.get("template_json"))
    except Exception:
        template = {}

    fonts = template.get("fonts") if isinstance(template.get("fonts"), dict) else {}
    colors = template.get("colors") if isinstance(template.get("colors"), dict) else {}
    sections_cfg = template.get("sections") if isinstance(template.get("sections"), dict) else {}
    layout = template.get("layout") if isinstance(template.get("layout"), list) else []
    page_cfg = template.get("page") if isinstance(template.get("page"), dict) else {}
    margins = page_cfg.get("margin_mm") if isinstance(page_cfg.get("margin_mm"), dict) else {}

    light_blue = _hex_to_rgb(colors.get("heading_fill"), (228, 239, 248))
    medium_blue = _hex_to_rgb(colors.get("heading_fill_emphasis"), (47, 111, 162))
    dark_blue = _hex_to_rgb(colors.get("heading"), (19, 60, 104))
    border_blue = _hex_to_rgb(colors.get("border"), (159, 191, 218))
    body_color = _hex_to_rgb(colors.get("text"), (48, 68, 88))

    pdf = FPDF(format=str(page_cfg.get("size") or "A4"), unit="mm")
    top = float(margins.get("top") or 12)
    right = float(margins.get("right") or 12)
    bottom = float(margins.get("bottom") or 16)
    left = float(margins.get("left") or 12)
    pdf.set_auto_page_break(auto=True, margin=bottom)
    pdf.set_margins(left, top, right)
    pdf.add_page()
    page_width = pdf.w - pdf.l_margin - pdf.r_margin

    def line_break(height=4):
        pdf.ln(height)

    def section(title, content, emphasized=False):
        if pdf.get_y() > 250:
            pdf.add_page()
        pdf.set_fill_color(*(medium_blue if emphasized else light_blue))
        pdf.set_text_color(*(255, 255, 255) if emphasized else dark_blue)
        pdf.set_draw_color(*border_blue)
        _apply_font(pdf, fonts, "heading", {"family": "helvetica", "size": 10.5, "weight": "bold", "color": "#133C68"})
        if emphasized:
            pdf.set_text_color(255, 255, 255)
        pdf.cell(page_width, 7, _pdf_text(title), border=1, ln=True, fill=True)
        start_y = pdf.get_y()
        _apply_font(pdf, fonts, "body", {"family": "helvetica", "size": 9.5, "weight": "normal", "color": "#304458"})
        pdf.set_text_color(*body_color)
        pdf.multi_cell(page_width, 5, _pdf_text(content or "Not recorded."), border=0)
        end_y = pdf.get_y()
        pdf.rect(pdf.l_margin, start_y, page_width, max(11, end_y - start_y), style="D")
        if end_y - start_y < 11:
            pdf.set_y(start_y + 11)
        line_break(3)

    def draw_header():
        title = template.get("title") or "Surgical Pathology Report"
        subtitle = template.get("subtitle") or "Precision Pathology | Digital Intelligence | Better Care"
        logo = template.get("logo")
        try:
            logo_size = float(template.get("logo_size") or 28)
        except (TypeError, ValueError):
            logo_size = 28.0
        logo_size = max(12.0, min(64.0, logo_size))
        logo_h = max(8.0, logo_size * 0.55)
        logo_w = 0.0
        logo_x = pdf.l_margin
        if template.get("logo_position") == "right":
            logo_x = pdf.l_margin + page_width - logo_size
        elif template.get("logo_position") == "center":
            logo_x = pdf.l_margin + (page_width / 2) - (logo_size / 2)
        logo_w = _write_template_logo(pdf, logo, logo_x, pdf.get_y(), max_w=logo_size, max_h=logo_h)
        text_x = pdf.l_margin + (logo_w + 4 if logo_w and template.get("logo_position", "left") == "left" else 0)
        pdf.set_xy(text_x, top)
        _apply_font(pdf, fonts, "title", {"family": "helvetica", "size": 16, "weight": "bold", "color": "#133C68"})
        pdf.cell(min(90, page_width - 70), 9, _pdf_text(title), ln=True)
        pdf.set_x(text_x)
        _apply_font(pdf, fonts, "label", {"family": "helvetica", "size": 8, "weight": "normal", "color": "#64748B"})
        pdf.cell(min(90, page_width - 70), 5, _pdf_text(subtitle), ln=True)
        header_details_x = pdf.l_margin + max(110, page_width - 58)
        pdf.set_xy(header_details_x, top)
        _apply_font(pdf, fonts, "label", {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#64748B"})
        report_number = f"REP-{datetime.now(timezone.utc).year}-{report['id']:04d}"
        header_rows = (
            ("Report No.", report_number),
            ("Case No.", case["case_id"]),
            ("Report Date", _format_report_date(report["finalized_at"] or report["created_at"])),
            ("Status", report["status"]),
        )
        for label, value in header_rows:
            pdf.cell(20, 5, f"{label}:")
            _apply_font(pdf, fonts, "body", {"family": "helvetica", "size": 8.5, "weight": "bold", "color": "#304458"})
            pdf.cell(34, 5, _pdf_text(value), ln=True)
            pdf.set_x(header_details_x)
            _apply_font(pdf, fonts, "label", {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#64748B"})
        pdf.set_y(max(pdf.get_y(), top + 28) + 4)

    def draw_patient_info(heading="Patient / Case Information"):
        pdf.set_fill_color(*light_blue)
        pdf.set_draw_color(*border_blue)
        _apply_font(pdf, fonts, "heading", {"family": "helvetica", "size": 10.5, "weight": "bold", "color": "#133C68"})
        pdf.cell(page_width, 7, _pdf_text(heading), border=1, ln=True, fill=True)
        info_top = pdf.get_y()
        left_x = pdf.l_margin
        mid_x = left_x + (page_width / 2)
        report_date = report["finalized_at"] or report["created_at"]
        left_rows = (
            ("Patient Name", case.get("patient_name") or "Not recorded"),
            ("Patient ID / MRN", case.get("patient_identifier") or case.get("medical_record_number") or "Not recorded"),
            ("Age / Sex", f"{_patient_age(case.get('date_of_birth'), report_date)} years / {case.get('sex') or 'Not recorded'}"),
            ("Accession No.", case.get("accession_number") or case.get("case_id")),
        )
        right_rows = (
            ("Specimen Type", ", ".join(str(s["specimen_type"]) for s in specimens if s.get("specimen_type")) or "Not recorded"),
            ("Collection Date", _format_report_date(case.get("accession_created_at") or case.get("created_at"))),
            ("Reported Date", _format_report_date(report.get("finalized_at") or report.get("created_at"))),
            ("Pathologist", report.get("reviewer_name") or case.get("reviewer") or "Not assigned"),
        )
        for index in range(4):
            y = info_top + index * 6.5
            pdf.set_xy(left_x + 4, y)
            _apply_font(pdf, fonts, "label", {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#64748B"})
            pdf.cell(32, 5, f"{left_rows[index][0]}:")
            _apply_font(pdf, fonts, "body", {"family": "helvetica", "size": 8.5, "weight": "bold", "color": "#304458"})
            pdf.cell(55, 5, _pdf_text(left_rows[index][1]))
            pdf.set_xy(mid_x + 4, y)
            _apply_font(pdf, fonts, "label", {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#64748B"})
            pdf.cell(30, 5, f"{right_rows[index][0]}:")
            _apply_font(pdf, fonts, "body", {"family": "helvetica", "size": 8.5, "weight": "bold", "color": "#304458"})
            pdf.cell(55, 5, _pdf_text(right_rows[index][1]))
        pdf.set_draw_color(*border_blue)
        pdf.rect(left_x, info_top, page_width, 29, style="D")
        pdf.line(mid_x, info_top, mid_x, info_top + 29)
        pdf.set_y(info_top + 33)

    def draw_slides(heading="Digital Slides Reviewed"):
        slide_lines = []
        for slide in slides:
            details = f": {slide['specimen_description']}" if slide.get("specimen_description") else ""
            slide_lines.append(f"{slide.get('label')} - {slide.get('stain') or 'Stain not recorded'}{details}")
        section(heading, "\n".join(slide_lines) or "No digital slides linked to this case.")

    def draw_findings(heading="Linked Findings and Supporting Annotations"):
        if not findings:
            return
        finding_text = []
        for index, finding in enumerate(findings, 1):
            links = []
            if finding.get("slide_id"):
                links.append(f"Slide: {finding.get('slide_label') or finding['slide_id']}")
            if finding.get("annotation_id"):
                source = f" ({finding['annotation_source_type']})" if finding.get("annotation_source_type") else ""
                links.append(f"Annotation: {finding.get('annotation_label') or finding['annotation_id']}{source}")
            suffix = f" [{'; '.join(links)}]" if links else ""
            finding_text.append(f"{index}. {finding.get('text') or 'Finding not described.'}{suffix}")
        section(heading, "\n".join(finding_text))

    def draw_signoff():
        pdf.set_draw_color(*dark_blue)
        pdf.line(pdf.l_margin, pdf.get_y() + 2, pdf.l_margin + page_width, pdf.get_y() + 2)
        pdf.ln(5)
        _apply_font(pdf, fonts, "heading", {"family": "helvetica", "size": 10, "weight": "bold", "color": "#133C68"})
        pdf.cell(page_width, 6, "Report Sign-off", ln=True)
        _apply_font(pdf, fonts, "body", {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#304458"})
        pdf.cell(page_width / 2, 6, f"Reviewing Pathologist: {_pdf_text(report.get('reviewer_name') or case.get('reviewer') or 'Not assigned')}")
        pdf.cell(page_width / 2, 6, f"Verification status: {_pdf_text(report.get('status'))}", ln=True)

    def draw_footer(text=None):
        _apply_font(pdf, fonts, "footer", {"family": "helvetica", "size": 7.5, "weight": "italic", "color": "#4B5F73"})
        pdf.cell(
            page_width,
            5,
            _pdf_text(text or "Confidential Medical Record - Intended for authorized clinical use only."),
        )

    def _meaningful(value: object) -> bool:
        text = str(value or "").strip()
        if not text:
            return False
        # Ignore empty template prompts like "[GROSS DESCRIPTION]"
        if text.startswith("[") and text.endswith("]") and "\n" not in text:
            return False
        return True

    specimen_fallback = "\n".join(
        filter(
            None,
            [
                f"{item.get('specimen_code')}: {item.get('description') or item.get('specimen_type') or ''}".strip(": ")
                for item in specimens
                if item.get("specimen_code") or item.get("description") or item.get("specimen_type")
            ],
        )
    )
    field_content = {
        "specimen_clinical": report.get("specimen_clinical") or specimen_fallback,
        "gross_description": report.get("gross_description"),
        "microscopic_findings": report.get("microscopic_findings"),
        "diagnosis": report.get("diagnosis"),
        "comments": report.get("comments"),
    }

    blocks = sorted(
        [b for b in layout if isinstance(b, dict) and b.get("enabled", True)],
        key=lambda item: int(item.get("order") or 0),
    )
    if not blocks:
        blocks = [
            {"type": "header", "order": 1},
            {"type": "patient_info", "order": 2},
            {"type": "section", "field": "specimen_clinical", "order": 3},
            {"type": "slides_list", "order": 4},
            {"type": "section", "field": "gross_description", "order": 5},
            {"type": "section", "field": "microscopic_findings", "order": 6},
            {"type": "section", "field": "diagnosis", "highlight": True, "order": 7},
            {"type": "section", "field": "comments", "order": 8},
            {"type": "findings", "order": 9},
            {"type": "signoff", "order": 10},
            {"type": "footer", "order": 11},
        ]

    omit_empty = template.get("omit_empty_sections", True) is not False

    for block in blocks:
        btype = block.get("type")
        if btype == "header":
            draw_header()
        elif btype == "patient_info":
            draw_patient_info(block.get("heading") or "Patient / Case Information")
        elif btype == "slides_list":
            if omit_empty and not slides:
                continue
            draw_slides(block.get("heading") or "Digital Slides Reviewed")
        elif btype == "findings":
            if omit_empty and not findings:
                continue
            draw_findings(block.get("heading") or "Linked Findings and Supporting Annotations")
        elif btype == "signoff":
            draw_signoff()
        elif btype == "footer":
            draw_footer(block.get("text"))
        elif btype == "section":
            field = block.get("field")
            if not field:
                continue
            value = field_content.get(field)
            if omit_empty and not _meaningful(value):
                continue
            heading = (
                block.get("heading")
                or sections_cfg.get(field)
                or field.replace("_", " ").title()
            )
            section(heading, value, emphasized=bool(block.get("highlight") or field == "diagnosis"))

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
