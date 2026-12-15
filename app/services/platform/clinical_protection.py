"""Clinical data protection: integrity checks, archival helpers, retention preview."""

from __future__ import annotations

import json
from contextlib import closing
from typing import Any, Callable


def _table_exists(db, name: str) -> bool:
    return bool(
        db.execute(
            "SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=?",
            (name,),
        ).fetchone()
    )


def _column_exists(db, table: str, column: str) -> bool:
    return bool(
        db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.COLUMNS
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=? AND COLUMN_NAME=?""",
            (table, column),
        ).fetchone()
    )


def run_integrity_checks(connect_fn: Callable, run_by: str | None = None) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    with closing(connect_fn()) as db:
        # Patient–case / accession consistency
        if _column_exists(db, "cases", "patient_id"):
            rows = db.execute(
                """
                SELECT TOP 100 c.id AS case_id, c.patient_id AS case_patient_id, a.patient_id AS accession_patient_id, a.id AS accession_id
                FROM dbo.cases c
                JOIN dbo.accessions a ON a.case_id = c.id
                WHERE c.patient_id IS NOT NULL AND a.patient_id IS NOT NULL AND c.patient_id <> a.patient_id
                """
            ).fetchall()
            findings.append({
                "check": "patient_case_accession_mismatch",
                "count": len(rows),
                "samples": [dict(r) for r in rows],
            })

        # Orphan slides (case missing)
        rows = db.execute(
            """
            SELECT TOP 100 s.id AS slide_id, s.case_id
            FROM dbo.slides s
            LEFT JOIN dbo.cases c ON c.id = s.case_id
            WHERE c.id IS NULL
            """
        ).fetchall()
        findings.append({"check": "orphan_slides", "count": len(rows), "samples": [dict(r) for r in rows]})

        # Orphan accessions without patient or case
        rows = db.execute(
            """
            SELECT TOP 100 id, case_id, patient_id, accession_number
            FROM dbo.accessions
            WHERE case_id IS NULL AND patient_id IS NULL
            """
        ).fetchall()
        findings.append({"check": "orphan_accessions", "count": len(rows), "samples": [dict(r) for r in rows]})

        # DICOM studies missing case while series has slide
        if _table_exists(db, "dicom_studies") and _column_exists(db, "dicom_studies", "case_id"):
            rows = db.execute(
                """
                SELECT TOP 100 st.id AS study_id, st.case_id, ds.slide_id
                FROM dbo.dicom_studies st
                JOIN dbo.dicom_series ds ON ds.study_id = st.id
                WHERE st.case_id IS NULL AND ds.slide_id IS NOT NULL
                """
            ).fetchall()
            findings.append({
                "check": "dicom_studies_missing_case",
                "count": len(rows),
                "samples": [dict(r) for r in rows],
            })

        # Imaging assets without case when slides reference them
        if _table_exists(db, "imaging_assets") and _column_exists(db, "slides", "asset_id"):
            rows = db.execute(
                """
                SELECT TOP 100 s.id AS slide_id, s.asset_id, a.case_id AS asset_case_id
                FROM dbo.slides s
                LEFT JOIN dbo.imaging_assets a ON a.id = s.asset_id
                WHERE s.asset_id IS NOT NULL AND a.id IS NULL
                """
            ).fetchall()
            findings.append({
                "check": "broken_slide_asset_links",
                "count": len(rows),
                "samples": [dict(r) for r in rows],
            })

        # AI jobs without model
        if _table_exists(db, "ai_jobs"):
            rows = db.execute(
                """
                SELECT TOP 100 j.id AS job_id, j.model_id
                FROM dbo.ai_jobs j
                LEFT JOIN dbo.ai_models m ON m.id = j.model_id
                WHERE m.id IS NULL
                """
            ).fetchall()
            findings.append({"check": "orphan_ai_jobs", "count": len(rows), "samples": [dict(r) for r in rows]})

        # Finalized reports without finalized_at
        rows = db.execute(
            """
            SELECT TOP 100 id, case_id, version
            FROM dbo.reports
            WHERE status = 'Finalized' AND finalized_at IS NULL
            """
        ).fetchall()
        findings.append({
            "check": "finalized_reports_missing_timestamp",
            "count": len(rows),
            "samples": [dict(r) for r in rows],
        })

        total = sum(int(item["count"]) for item in findings)
        status = "Healthy" if total == 0 else "Findings"
        if _table_exists(db, "data_integrity_checks"):
            db.execute(
                """INSERT INTO dbo.data_integrity_checks (check_name, status, finding_count, details_json, run_by)
                   VALUES ('enterprise_validation', ?, ?, ?, ?)""",
                (status, total, json.dumps(findings, default=str), run_by),
            )
            db.commit()

    return {"status": status, "finding_count": total, "checks": findings}


def archive_case(connect_fn: Callable, case_id: int, actor: str, reason: str, org_num: int | None = None) -> dict:
    with closing(connect_fn()) as db:
        case = db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        if not case:
            raise LookupError("Case not found")
        if _column_exists(db, "patients", "legal_hold") and case.get("patient_id") if hasattr(case, "get") else None:
            pass
        patient_id = None
        try:
            patient_id = case["patient_id"]
        except Exception:
            patient_id = None
        if patient_id and _column_exists(db, "patients", "legal_hold"):
            patient = db.execute("SELECT legal_hold FROM patients WHERE id=?", (patient_id,)).fetchone()
            if patient and int(patient["legal_hold"] or 0) == 1:
                raise PermissionError("Case patient is under legal hold")
        if not _column_exists(db, "cases", "archived_at"):
            raise RuntimeError("cases.archived_at is not available")
        db.execute(
            "UPDATE cases SET archived_at=SYSUTCDATETIME(), archive_reason=? WHERE id=? AND archived_at IS NULL",
            (reason[:1000], case_id),
        )
        if _table_exists(db, "clinical_deletion_events"):
            db.execute(
                """INSERT INTO clinical_deletion_events (entity_type, entity_id, org_num, action, reason, actor_username, details_json)
                   VALUES ('case', ?, ?, 'archive', ?, ?, ?)""",
                (case_id, org_num, reason[:2000], actor, json.dumps({"case_id": case_id})),
            )
        db.commit()
    return {"id": case_id, "action": "archive"}


def retention_preview(connect_fn: Callable, days: int = 3650) -> dict:
    with closing(connect_fn()) as db:
        counts = {
            "audit_events": db.execute(
                "SELECT COUNT(*) AS n FROM audit_log WHERE created_at < DATEADD(day, ?, SYSUTCDATETIME())",
                (-days,),
            ).fetchone()["n"],
            "integration_events": db.execute(
                "SELECT COUNT(*) AS n FROM integration_events WHERE created_at < DATEADD(day, ?, SYSUTCDATETIME())",
                (-days,),
            ).fetchone()["n"],
        }
        if _column_exists(db, "cases", "archived_at"):
            counts["archived_cases"] = db.execute(
                "SELECT COUNT(*) AS n FROM cases WHERE archived_at IS NOT NULL AND archived_at < DATEADD(day, ?, SYSUTCDATETIME())",
                (-days,),
            ).fetchone()["n"]
        if _column_exists(db, "patients", "retention_until"):
            counts["patients_past_retention"] = db.execute(
                """SELECT COUNT(*) AS n FROM patients
                   WHERE retention_until IS NOT NULL AND retention_until < SYSUTCDATETIME()
                     AND ISNULL(legal_hold, 0) = 0 AND archived_at IS NULL"""
            ).fetchone()["n"]
    return {"retention_days": days, "preview_only": True, "eligible": counts}


def migration_status(connect_fn: Callable) -> dict:
    with closing(connect_fn()) as db:
        if not _table_exists(db, "schema_migration_log"):
            return {"available": False, "items": []}
        rows = db.execute(
            """
            SELECT script_name, batch_index, status, error_detail, applied_at
            FROM schema_migration_log
            ORDER BY id DESC
            OFFSET 0 ROWS FETCH NEXT 200 ROWS ONLY
            """
        ).fetchall()
    return {"available": True, "items": [dict(r) for r in rows]}
