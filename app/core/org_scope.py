"""Organization isolation helpers for clinical and AI records."""

from __future__ import annotations

from fastapi import HTTPException


def is_super_admin(user: dict | None) -> bool:
    if not user:
        return False
    role = (user.get("role") or "").strip()
    if role == "Super Administrator":
        return True
    username = (user.get("username") or "").strip().lower()
    return username in {"etdadmin", "etddev"}


def user_org_num(user: dict | None) -> int | None:
    if not user or is_super_admin(user):
        return None
    value = user.get("org_num")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def user_branch_num(user: dict | None) -> int | None:
    if not user or is_super_admin(user):
        return None
    value = user.get("branch_num")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def row_value(row, key: str, default=None):
    if row is None:
        return default
    try:
        if hasattr(row, "keys") and key in row.keys():
            return row[key]
    except Exception:
        pass
    try:
        return row[key]
    except Exception:
        return default


def row_org_num(row) -> int | None:
    value = row_value(row, "org_num")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def org_filter_sql(column: str, user: dict | None, params: list) -> str:
    """Append org filter for non–super-admin users. Mutates params."""
    org = user_org_num(user)
    if org is None:
        return ""
    params.append(org)
    return f" AND ({column} = ? OR {column} IS NULL)"


def assert_org_access(record_org: int | None, user: dict | None, entity: str = "record") -> None:
    """Deny cross-org access. Legacy NULL org_num remains readable during backfill."""
    if is_super_admin(user):
        return
    org = user_org_num(user)
    if org is None:
        return
    if record_org is not None and int(record_org) != org:
        raise HTTPException(403, f"Access denied for this {entity}")


def assert_row_org_access(row, user: dict | None, entity: str = "record") -> None:
    assert_org_access(row_org_num(row), user, entity)


def assert_branch_belongs_to_org(db, branch_num: int | None, org_num: int | None) -> None:
    if branch_num is None or org_num is None:
        return
    row = db.execute(
        """SELECT 1 AS ok FROM organization_branches
           WHERE branch_number = ? AND organization_number = ? AND ISNULL(is_deleted, 0) = 0""",
        (branch_num, org_num),
    ).fetchone()
    if not row:
        raise HTTPException(400, "Selected branch does not belong to the assigned organization")


def column_exists(db, table: str, column: str) -> bool:
    row = db.execute(
        """SELECT 1 AS ok FROM INFORMATION_SCHEMA.COLUMNS
           WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ? AND COLUMN_NAME = ?""",
        (table, column),
    ).fetchone()
    return bool(row)


def table_columns(db, table: str) -> set[str]:
    """Return lowercase column names for a dbo table (cursor-key safe)."""
    rows = db.execute(
        """SELECT COLUMN_NAME AS name FROM INFORMATION_SCHEMA.COLUMNS
           WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?""",
        (table,),
    ).fetchall()
    names: set[str] = set()
    for row in rows:
        value = row_value(row, "name")
        if value is None:
            value = row_value(row, "COLUMN_NAME") or row_value(row, "column_name")
        if value is not None:
            names.add(str(value))
    return names


def resolve_case_org(db, case_id: int) -> int | None:
    if not column_exists(db, "cases", "org_num"):
        return None
    row = db.execute("SELECT org_num FROM cases WHERE id = ?", (case_id,)).fetchone()
    return row_org_num(row) if row else None


def resolve_slide_org(db, slide_id: int) -> int | None:
    if column_exists(db, "slides", "org_num"):
        row = db.execute("SELECT org_num, case_id FROM slides WHERE id = ?", (slide_id,)).fetchone()
        if row and row_org_num(row) is not None:
            return row_org_num(row)
        if row:
            return resolve_case_org(db, row["case_id"])
    row = db.execute("SELECT case_id FROM slides WHERE id = ?", (slide_id,)).fetchone()
    if not row:
        return None
    return resolve_case_org(db, row["case_id"])


def assert_case_org_access(db, case_id: int, user: dict | None) -> None:
    assert_org_access(resolve_case_org(db, case_id), user, "case")


def assert_slide_org_access(db, slide_id: int, user: dict | None) -> None:
    assert_org_access(resolve_slide_org(db, slide_id), user, "slide")


def assert_report_org_access(db, report_id: int, user: dict | None) -> None:
    if column_exists(db, "reports", "org_num"):
        row = db.execute("SELECT org_num, case_id FROM reports WHERE id = ?", (report_id,)).fetchone()
        if row and row_org_num(row) is not None:
            assert_org_access(row_org_num(row), user, "report")
            return
        if row:
            assert_case_org_access(db, row["case_id"], user)
            return
    row = db.execute("SELECT case_id FROM reports WHERE id = ?", (report_id,)).fetchone()
    if row:
        assert_case_org_access(db, row["case_id"], user)
