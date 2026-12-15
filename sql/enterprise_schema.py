"""Apply enterprise schema migrations at runtime (idempotent SQL Server DDL)."""

from __future__ import annotations

from pathlib import Path

MIGRATION_FILES = (
    "20261215_phase1_schema_reconcile.sql",
    "20261215_phase2_patient_org.sql",
    "20261215_phase3_radiology.sql",
    "20261215_phase4_imaging_assets.sql",
    "20261215_phase5_ai_traceability.sql",
    "20261215_phase6_report_versioning.sql",
    "20261215_phase8_clinical_protection.sql",
)


def _split_batches(sql: str) -> list[str]:
    batches: list[str] = []
    current: list[str] = []
    for line in sql.splitlines():
        if line.strip().upper() == "GO":
            batch = "\n".join(current).strip()
            if batch:
                batches.append(batch)
            current = []
        else:
            current.append(line)
    trailing = "\n".join(current).strip()
    if trailing:
        batches.append(trailing)
    return batches


def apply_enterprise_schema(connect_fn) -> dict:
    """Run all enterprise migration scripts. Safe to call on every startup.

    Continues past individual batch failures so later batches/scripts still apply
    (migration failure recovery). Returns applied files and per-batch errors.
    """
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    applied: list[str] = []
    errors: list[str] = []
    with connect_fn() as db:
        db.execute(
            """
            IF OBJECT_ID('dbo.schema_migration_log','U') IS NULL
            CREATE TABLE dbo.schema_migration_log (
                id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
                script_name VARCHAR(255) NOT NULL,
                batch_index INT NOT NULL,
                status VARCHAR(30) NOT NULL,
                error_detail NVARCHAR(2000) NULL,
                applied_at DATETIME2 NOT NULL CONSTRAINT DF_schema_migration_log_applied DEFAULT (SYSUTCDATETIME())
            )
            """
        )
        db.commit()
        for name in MIGRATION_FILES:
            path = migrations_dir / name
            if not path.is_file():
                errors.append(f"missing:{name}")
                continue
            file_ok = True
            batches = _split_batches(path.read_text(encoding="utf-8"))
            for index, batch in enumerate(batches):
                try:
                    db.execute(batch)
                    db.commit()
                    try:
                        db.execute(
                            """INSERT INTO dbo.schema_migration_log (script_name, batch_index, status)
                               VALUES (?, ?, 'Succeeded')""",
                            (name, index),
                        )
                        db.commit()
                    except Exception:
                        try:
                            db.rollback()
                        except Exception:
                            pass
                except Exception as exc:  # noqa: BLE001
                    file_ok = False
                    try:
                        db.rollback()
                    except Exception:
                        pass
                    detail = str(exc)[:1800]
                    errors.append(f"{name}#{index}:{detail}")
                    try:
                        db.execute(
                            """INSERT INTO dbo.schema_migration_log (script_name, batch_index, status, error_detail)
                               VALUES (?, ?, 'Failed', ?)""",
                            (name, index, detail),
                        )
                        db.commit()
                    except Exception:
                        try:
                            db.rollback()
                        except Exception:
                            pass
            if file_ok:
                applied.append(name)
            else:
                # Still mark as partially applied for operators
                applied.append(f"{name}:partial")
    return {"applied": applied, "errors": errors}
