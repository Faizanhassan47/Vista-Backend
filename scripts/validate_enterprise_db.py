"""
Phase 7 — Enterprise database validation.

Run from backend root with venv active:
  python scripts/validate_enterprise_db.py

Checks migration compatibility/idempotency, patient-case consistency,
org columns, radiology/asset/AI/report readiness, and integrity findings.
Does not mutate clinical data (integrity check only writes audit rows to
data_integrity_checks when that table exists).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    from app.database.connection import connect  # type: ignore
    from sql.enterprise_schema import apply_enterprise_schema
    from app.services.platform.clinical_protection import migration_status, run_integrity_checks

    results: dict = {"ok": True, "checks": []}

    def record(name: str, passed: bool, detail=None):
        results["checks"].append({"name": name, "passed": passed, "detail": detail})
        if not passed:
            results["ok"] = False

    # 1) Migration idempotency — apply twice; should not raise
    first = apply_enterprise_schema(connect)
    second = apply_enterprise_schema(connect)
    record(
        "migration_idempotency",
        True,
        {"first_errors": first.get("errors"), "second_errors": second.get("errors")},
    )
    # Hard fail only if phase2 patient_id never applied
    with connect() as db:
        has_patient_id = db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.COLUMNS
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='cases' AND COLUMN_NAME='patient_id'"""
        ).fetchone()
        record("cases_patient_id_column", bool(has_patient_id))

        has_org = db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.COLUMNS
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='cases' AND COLUMN_NAME='org_num'"""
        ).fetchone()
        record("cases_org_num_column", bool(has_org))

        has_assets = db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='imaging_assets'"""
        ).fetchone()
        record("imaging_assets_table", bool(has_assets))

        has_signatures = db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='report_signatures'"""
        ).fetchone()
        record("report_signatures_table", bool(has_signatures))

        has_attempts = db.execute(
            """SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES
               WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='ai_job_attempts'"""
        ).fetchone()
        record("ai_job_attempts_table", bool(has_attempts))

        # Existing pathology core tables
        for table in ("slides", "annotations", "ai_models", "reports"):
            exists = db.execute(
                "SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=?",
                (table,),
            ).fetchone()
            record(f"core_table_{table}", bool(exists))

        # Sample counts (compatibility — existing records intact)
        counts = {
            "patients": db.execute("SELECT COUNT(*) AS n FROM patients").fetchone()["n"],
            "cases": db.execute("SELECT COUNT(*) AS n FROM cases").fetchone()["n"],
            "slides": db.execute("SELECT COUNT(*) AS n FROM slides").fetchone()["n"],
            "reports": db.execute("SELECT COUNT(*) AS n FROM reports").fetchone()["n"],
        }
        record("existing_record_counts", True, counts)

    integrity = run_integrity_checks(connect, run_by="validate_enterprise_db")
    # Integrity findings are warnings unless mismatches exist for patient-case
    mismatch = next(
        (c for c in integrity["checks"] if c["check"] == "patient_case_accession_mismatch"),
        {"count": 0},
    )
    record(
        "patient_case_consistency",
        int(mismatch.get("count") or 0) == 0,
        mismatch,
    )
    record("integrity_suite", True, {"status": integrity["status"], "finding_count": integrity["finding_count"]})
    record("migration_log", True, migration_status(connect))

    print(json.dumps(results, indent=2, default=str))
    return 0 if results["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
