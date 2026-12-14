"""
Pathology Case & Slide Reports API.
Endpoints for managing draft, finalized, PDF, HTML, and CSV pathology reports.
"""

from contextlib import closing
import csv
from datetime import datetime, timezone
import html
from io import StringIO
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app.core.security import ADMIN_ROLES, CLINICAL_READ_ROLES, ROLE_PATHOLOGIST
from app.services.ai_evidence_service import list_verified_findings_for_case
from app.services.export import export


class ReportFindingCreate(BaseModel):
    slide_id: Optional[int] = None
    annotation_id: Optional[int] = None
    text: str = Field(default="", max_length=4000)
    sort_order: int = 0


class ReportUpdate(BaseModel):
    specimen_clinical: str = Field(default="", max_length=4000)
    gross_description: str = Field(default="", max_length=4000)
    microscopic_findings: str = Field(default="", max_length=4000)
    diagnosis: str = Field(default="", max_length=4000)
    comments: str = Field(default="", max_length=4000)
    reviewer_name: str = Field(default="", max_length=120)
    findings: List[ReportFindingCreate] = []


def create_reports_router(connect, require_roles, get_current_user, get_case_fn, require_assigned_case_fn, audit):
    router = APIRouter(tags=["Reports"])

    pathologist_and_admin = ADMIN_ROLES + [ROLE_PATHOLOGIST]

    def serialize_report(row):
        report = dict(row)
        with closing(connect()) as db:
            findings = db.execute(
                """SELECT rf.*, s.label AS slide_label, a.label AS annotation_label,
                          a.category AS annotation_category, a.source_type AS annotation_source_type
                   FROM report_findings rf
                   LEFT JOIN slides s ON s.id = rf.slide_id
                   LEFT JOIN annotations a ON a.id = rf.annotation_id
                   WHERE rf.report_id = ?
                   ORDER BY rf.sort_order""",
                (report["id"],)
            ).fetchall()
            patient = db.execute(
                """SELECT TOP 1 p.display_label, p.patient_identifier, p.medical_record_number
                   FROM accessions a
                   JOIN patients p ON p.id = a.patient_id
                   WHERE a.case_id = ?
                   ORDER BY a.created_at DESC""",
                (report["case_id"],),
            ).fetchone()
        report["findings"] = [dict(f) for f in findings]
        if patient:
            report["patient_name"] = patient["display_label"]
            report["patient_identifier"] = patient["patient_identifier"]
            report["medical_record_number"] = patient["medical_record_number"]
        return report

    @router.get("/api/cases/{case_pk}/reports", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def list_reports(case_pk: int, current_user: dict = Depends(get_current_user)):
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        with closing(connect()) as db:
            rows = db.execute(
                "SELECT * FROM reports WHERE case_id = ? ORDER BY version DESC",
                (case_pk,)
            ).fetchall()
        return [serialize_report(row) for row in rows]

    @router.get("/api/cases/{case_pk}/ai-report-draft", dependencies=[Depends(require_roles(pathologist_and_admin))])
    def ai_report_draft(case_pk: int, current_user: dict = Depends(get_current_user)):
        """Draft microscopic text from explicitly Accepted/Corrected Evidence Map findings only."""
        case = get_case_fn(case_pk)
        require_assigned_case_fn(case, current_user)
        findings = list_verified_findings_for_case(connect, case_pk)
        if not findings:
            raise HTTPException(
                404,
                "No verified Evidence Map findings are available for this case. Accept or Correct findings before inserting an AI-assisted draft.",
            )

        lines = [
            "AI-ASSISTED MICROSCOPIC FINDINGS DRAFT",
            "Research-use output only. Limited to pathologist-verified Evidence Map findings. Model scores are uncalibrated and this draft is not a diagnosis.",
            "",
        ]
        for item in findings:
            slide = item.get("slide_label") or "Unlabelled slide"
            stain = f" ({item['stain']})" if item.get("stain") else ""
            score = item.get("score")
            score_text = (
                f"; uncalibrated score {float(score):.3f}"
                if score is not None
                else ""
            )
            lines.append(
                f"- {slide}{stain}: verified {item.get('finding_type')} "
                f"({item.get('label') or 'unlabelled'}) via {item.get('model_name')} "
                f"{item.get('model_version') or ''} [{item.get('review_status')}]"
                f"{score_text}; source {item.get('source_kind')}#{item.get('source_analysis_id')} "
                f"/ evidence #{item.get('id')}."
            )
            lines.append(
                "  Calibration: uncalibrated model output — not a clinical probability."
            )

        draft = "\n".join(lines)
        return {
            "microscopic_findings": draft[:4000],
            "result_count": len(findings),
            "disclaimer": lines[1],
            "source": "ai_evidence_findings",
            "review_required": True,
        }

    @router.post("/api/cases/{case_pk}/reports", status_code=201, dependencies=[Depends(require_roles(pathologist_and_admin))])
    def create_draft_report(case_pk: int, current_user: dict = Depends(get_current_user)):
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        with closing(connect()) as db:
            existing_draft = db.execute(
                "SELECT * FROM reports WHERE case_id = ? AND status = 'Draft'", (case_pk,)
            ).fetchone()
            if existing_draft:
                return serialize_report(existing_draft)

            latest = db.execute(
                "SELECT TOP 1 version FROM reports WHERE case_id = ? ORDER BY version DESC",
                (case_pk,)
            ).fetchone()
            next_version = (latest["version"] + 1) if latest else 1

            prev = db.execute(
                "SELECT TOP 1 * FROM reports WHERE case_id = ? AND status = 'Finalized' ORDER BY version DESC",
                (case_pk,)
            ).fetchone()

            if prev:
                cursor = db.execute(
                    """INSERT INTO reports 
                       (case_id, version, status, specimen_clinical, gross_description, 
                        microscopic_findings, diagnosis, comments, reviewer_name)
                       VALUES (?, ?, 'Draft', ?, ?, ?, ?, ?, ?)""",
                    (case_pk, next_version, prev["specimen_clinical"], prev["gross_description"],
                     prev["microscopic_findings"], prev["diagnosis"], prev["comments"], current_user["display_name"])
                )
                new_id = cursor.lastrowid
                findings = db.execute("SELECT * FROM report_findings WHERE report_id = ?", (prev["id"],)).fetchall()
                for f in findings:
                    db.execute(
                        "INSERT INTO report_findings (report_id, slide_id, annotation_id, text, sort_order) VALUES (?, ?, ?, ?, ?)",
                        (new_id, f["slide_id"], f["annotation_id"], f["text"], f["sort_order"])
                    )
            else:
                cursor = db.execute(
                    "INSERT INTO reports (case_id, version, status, reviewer_name) VALUES (?, ?, 'Draft', ?)",
                    (case_pk, next_version, current_user['display_name'])
                )
                new_id = cursor.lastrowid

            audit(db, current_user["username"], "report.create_draft", "report", new_id, f"case_id={case_pk}; version={next_version}")
            db.commit()
            row = db.execute("SELECT * FROM reports WHERE id = ?", (new_id,)).fetchone()
        return serialize_report(row)

    @router.patch("/api/reports/{report_id}", dependencies=[Depends(require_roles(pathologist_and_admin))])
    def update_report(report_id: int, update: ReportUpdate, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            report = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "Report not found")
            require_assigned_case_fn(get_case_fn(report["case_id"]), current_user)
            if report["status"] != "Draft":
                raise HTTPException(400, "Cannot edit a finalized report")

            db.execute(
                """UPDATE reports SET 
                   specimen_clinical=?, gross_description=?, microscopic_findings=?, 
                   diagnosis=?, comments=?, reviewer_name=?
                   WHERE id = ?""",
                (update.specimen_clinical.strip(), update.gross_description.strip(),
                 update.microscopic_findings.strip(), update.diagnosis.strip(),
                 update.comments.strip(), current_user["display_name"], report_id)
            )

            db.execute("DELETE FROM report_findings WHERE report_id = ?", (report_id,))
            for f in update.findings:
                if f.slide_id:
                    slide = db.execute("SELECT id, case_id FROM slides WHERE id = ?", (f.slide_id,)).fetchone()
                    if not slide or slide["case_id"] != report["case_id"]:
                        raise HTTPException(400, f"Slide {f.slide_id} is invalid or not in this case")
                if f.annotation_id:
                    ann = db.execute("SELECT id, slide_id FROM annotations WHERE id = ?", (f.annotation_id,)).fetchone()
                    if not ann or ann["slide_id"] != f.slide_id:
                        raise HTTPException(400, f"Annotation {f.annotation_id} is invalid or not in slide {f.slide_id}")

                db.execute(
                    "INSERT INTO report_findings (report_id, slide_id, annotation_id, text, sort_order) VALUES (?, ?, ?, ?, ?)",
                    (report_id, f.slide_id, f.annotation_id, f.text.strip(), f.sort_order)
                )
            audit(db, current_user["username"], "report.update", "report", report_id, f"findings={len(update.findings)}")
            db.commit()
            row = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        return serialize_report(row)

    @router.post("/api/reports/{report_id}/finalize", dependencies=[Depends(require_roles(pathologist_and_admin))])
    def finalize_report(report_id: int, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            report = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "Report not found")
            require_assigned_case_fn(get_case_fn(report["case_id"]), current_user)
            if report["status"] == "Finalized":
                return serialize_report(report)

            now = datetime.now(timezone.utc).replace(tzinfo=None)
            db.execute("UPDATE reports SET status = 'Finalized', finalized_at = ? WHERE id = ?", (now, report_id))
            db.execute(
                "UPDATE cases SET status = 'Reviewed' WHERE id = ? AND CAST(status AS NVARCHAR(100)) <> 'Reviewed'",
                (report["case_id"],),
            )
            audit(db, current_user["username"], "report.finalize", "report", report_id, f"case_id={report['case_id']}; version={report['version']}")
            db.commit()
            row = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        try:
            from app.services.hl7_apply import deliver_final_result
            deliver_final_result(report["case_id"], row.get("diagnosis") or "")
        except Exception:
            pass
        return serialize_report(row)

    @router.get("/api/reports/{report_id}/pdf", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def export_report_pdf(report_id: int, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            report = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "Report not found")
            case = db.execute(
                """SELECT c.*, a.accession_number, a.created_at AS accession_created_at,
                          p.patient_identifier, p.medical_record_number, p.display_label AS patient_name,
                          p.date_of_birth, p.sex
                   FROM cases c
                   OUTER APPLY (
                       SELECT TOP 1 ax.patient_id, ax.accession_number, ax.created_at
                       FROM accessions ax WHERE ax.case_id = c.id ORDER BY ax.created_at DESC
                   ) a
                   LEFT JOIN patients p ON p.id = a.patient_id
                   WHERE c.id = ?""",
                (report["case_id"],),
            ).fetchone()
            if not case:
                raise HTTPException(404, "Case not found")
            require_assigned_case_fn(case, current_user)
            specimens = db.execute(
                """SELECT s.specimen_code, s.specimen_type, s.description
                   FROM accessions a JOIN specimens s ON s.accession_id = a.id
                   WHERE a.case_id = ? ORDER BY s.created_at, s.id""",
                (case["id"],),
            ).fetchall()
            slides = db.execute(
                """SELECT id, label, stain, specimen_description, created_at
                   FROM slides WHERE case_id = ? ORDER BY created_at, id""",
                (case["id"],),
            ).fetchall()
            findings = db.execute(
                """SELECT rf.*, s.label AS slide_label, a.label AS annotation_label,
                          a.category AS annotation_category, a.source_type AS annotation_source_type
                   FROM report_findings rf
                   LEFT JOIN slides s ON s.id = rf.slide_id
                   LEFT JOIN annotations a ON a.id = rf.annotation_id
                   WHERE rf.report_id = ?
                   ORDER BY rf.sort_order""",
                (report_id,),
            ).fetchall()

        output, filename = export(
            "report",
            {
                "report": dict(report),
                "case": dict(case),
                "specimens": [dict(item) for item in specimens],
                "slides": [dict(item) for item in slides],
                "findings": [dict(item) for item in findings],
            },
            exported_by=current_user.get("username") or "",
        )
        return Response(
            content=output,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    @router.get("/api/reports/{report_id}/csv", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def export_report_csv(report_id: int, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            report = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "Report not found")
            case = db.execute("SELECT * FROM cases WHERE id = ?", (report["case_id"],)).fetchone()
            if not case:
                raise HTTPException(404, "Case not found")
            require_assigned_case_fn(case, current_user)
            findings = db.execute("SELECT * FROM report_findings WHERE report_id = ? ORDER BY sort_order", (report_id,)).fetchall()

        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["case_id", "report_version", "status", "reviewer", "section", "value", "slide_id", "annotation_id"])
        for key, label in (
            ("specimen_clinical", "Specimen and clinical"),
            ("gross_description", "Gross description"),
            ("microscopic_findings", "Microscopic findings"),
            ("diagnosis", "Diagnosis"),
            ("comments", "Comments"),
        ):
            writer.writerow([case["case_id"], report["version"], report["status"], report["reviewer_name"], label, report[key], "", ""])
        for finding in findings:
            writer.writerow([case["case_id"], report["version"], report["status"], report["reviewer_name"], "Finding", finding["text"], finding["slide_id"] or "", finding["annotation_id"] or ""])
        return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=report_{case['case_id']}_v{report['version']}.csv"})

    @router.get("/api/reports/{report_id}/html", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def export_report_html(report_id: int, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            report = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
            if not report:
                raise HTTPException(404, "Report not found")
            case = db.execute("SELECT * FROM cases WHERE id = ?", (report["case_id"],)).fetchone()
            if not case:
                raise HTTPException(404, "Case not found")
            require_assigned_case_fn(case, current_user)

        sections = "".join(f"<section><h2>{html.escape(label)}</h2><p>{html.escape(str(report[key] or ''))}</p></section>" for key, label in (
            ("specimen_clinical", "Specimen and clinical"),
            ("gross_description", "Gross description"),
            ("microscopic_findings", "Microscopic findings"),
            ("diagnosis", "Diagnosis"),
            ("comments", "Comments"),
        ))
        document = f"<!doctype html><html><head><meta charset='utf-8'><title>Report {html.escape(case['case_id'])}</title></head><body><main><h1>Pathology report</h1><p>Case {html.escape(case['case_id'])} · Version {report['version']} · {html.escape(report['status'])}</p>{sections}<footer>Reviewer: {html.escape(report['reviewer_name'])}</footer></main></body></html>"
        return Response(document, media_type="text/html", headers={"Content-Disposition": f"attachment; filename=report_{case['case_id']}_v{report['version']}.html"})

    return router
