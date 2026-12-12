"""Organization and branch management APIs."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.security import ADMIN_ROLES


def next_sequential_id(db, table: str) -> int:
    """Return MAX(id)+1 under a table lock so inserts stay sequential."""
    allowed = {"users", "organization", "organization_branches"}
    if table not in allowed:
        raise ValueError(f"Unsupported table for sequential id: {table}")
    row = db.execute(
        f"SELECT ISNULL(MAX(id), 0) + 1 AS next_id FROM {table} WITH (UPDLOCK, HOLDLOCK)"
    ).fetchone()
    return int(row["next_id"])


def reseed_identity(db, table: str) -> None:
    allowed = {"users", "organization", "organization_branches"}
    if table not in allowed:
        raise ValueError(f"Unsupported table for reseed: {table}")
    row = db.execute(f"SELECT ISNULL(MAX(id), 0) AS max_id FROM {table}").fetchone()
    max_id = int(row["max_id"] or 0)
    db.execute(f"DBCC CHECKIDENT ('{table}', RESEED, {max_id})")


def insert_with_sequential_id(db, table: str, columns: list[str], values: tuple) -> int:
    next_id = next_sequential_id(db, table)
    col_sql = ", ".join(["id", *columns])
    placeholders = ", ".join(["?"] * (len(values) + 1))
    db.execute(f"SET IDENTITY_INSERT {table} ON")
    try:
        cursor = db.execute(
            f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
            (next_id, *values),
        )
    finally:
        db.execute(f"SET IDENTITY_INSERT {table} OFF")
    reseed_identity(db, table)
    return next_id if cursor.lastrowid in (None, -1, 0) else (cursor.lastrowid or next_id)


class OrganizationCreate(BaseModel):
    organization_name: str = Field(min_length=1, max_length=255)
    organization_location: str | None = Field(default=None, max_length=255)
    organization_address: str | None = Field(default=None, max_length=1000)
    organization_number: int | None = None


class OrganizationUpdate(BaseModel):
    organization_name: str = Field(min_length=1, max_length=255)
    organization_location: str | None = Field(default=None, max_length=255)
    organization_address: str | None = Field(default=None, max_length=1000)


class BranchCreate(BaseModel):
    organization_number: int
    branch_name: str = Field(min_length=1, max_length=255)
    branch_location: str | None = Field(default=None, max_length=255)
    branch_address: str | None = Field(default=None, max_length=1000)
    branch_number: int | None = None


class BranchUpdate(BaseModel):
    branch_name: str = Field(min_length=1, max_length=255)
    branch_location: str | None = Field(default=None, max_length=255)
    branch_address: str | None = Field(default=None, max_length=1000)
    organization_number: int | None = None


def create_organization_router(connect, require_roles, audit):
    router = APIRouter(tags=["organizations"])

    @router.get("/api/organizations")
    def list_organizations(_=Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            rows = db.execute(
                """
                SELECT o.id, o.organization_name, o.organization_number, o.organization_location,
                       o.organization_address, o.created_at, o.created_by,
                       u.username AS created_by_username,
                       (SELECT COUNT(*) FROM organization_branches b WHERE b.organization_number = o.organization_number AND ISNULL(b.is_deleted, 0) = 0) AS branch_count
                FROM organization o
                LEFT JOIN users u ON u.id = o.created_by
                WHERE ISNULL(o.is_deleted, 0) = 0
                ORDER BY o.organization_number
                """
            ).fetchall()
            return [dict(row) for row in rows]

    @router.post("/api/organizations", status_code=201)
    def create_organization(item: OrganizationCreate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            next_id = next_sequential_id(db, "organization")
            org_number = item.organization_number or next_id
            existing = db.execute(
                "SELECT id FROM organization WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                (org_number,),
            ).fetchone()
            if existing:
                raise HTTPException(409, "Organization number already exists")
            created_by = current_user.get("id")
            db.execute("SET IDENTITY_INSERT organization ON")
            try:
                db.execute(
                    """
                    INSERT INTO organization (
                        id, organization_name, organization_number, organization_location,
                        organization_address, created_at, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        next_id,
                        item.organization_name.strip(),
                        org_number,
                        (item.organization_location or "").strip() or None,
                        (item.organization_address or "").strip() or None,
                        datetime.now(timezone.utc),
                        created_by,
                    ),
                )
            finally:
                db.execute("SET IDENTITY_INSERT organization OFF")
            reseed_identity(db, "organization")
            audit(db, current_user["username"], "organization.create", "organization", next_id, str(org_number))
            db.commit()
            row = db.execute(
                "SELECT * FROM organization WHERE id = ?", (next_id,)
            ).fetchone()
            return dict(row)

    @router.patch("/api/organizations/{organization_id}")
    def update_organization(organization_id: int, item: OrganizationUpdate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            org = db.execute(
                "SELECT id FROM organization WHERE id = ? AND ISNULL(is_deleted, 0) = 0",
                (organization_id,),
            ).fetchone()
            if not org:
                raise HTTPException(404, "Organization not found")
            db.execute(
                """
                UPDATE organization
                SET organization_name = ?, organization_location = ?, organization_address = ?
                WHERE id = ?
                """,
                (
                    item.organization_name.strip(),
                    (item.organization_location or "").strip() or None,
                    (item.organization_address or "").strip() or None,
                    organization_id,
                ),
            )
            audit(db, current_user["username"], "organization.update", "organization", organization_id)
            db.commit()
            row = db.execute("SELECT * FROM organization WHERE id = ?", (organization_id,)).fetchone()
            return dict(row)

    @router.delete("/api/organizations/{organization_id}")
    def delete_organization(organization_id: int, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            org = db.execute(
                "SELECT id, organization_number FROM organization WHERE id = ? AND ISNULL(is_deleted, 0) = 0",
                (organization_id,),
            ).fetchone()
            if not org:
                raise HTTPException(404, "Organization not found")
            # Soft-delete organization and its branches; keep rows in the database.
            db.execute(
                "UPDATE organization_branches SET is_deleted = 1 WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                (org["organization_number"],),
            )
            db.execute(
                "UPDATE organization SET is_deleted = 1 WHERE id = ?",
                (organization_id,),
            )
            audit(db, current_user["username"], "organization.soft_delete", "organization", organization_id)
            db.commit()
            return {"message": "Organization deleted"}

    @router.get("/api/organization-branches")
    def list_branches(organization_number: int | None = None, _=Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            if organization_number is not None:
                rows = db.execute(
                    """
                    SELECT b.*, o.organization_name, u.username AS created_by_username
                    FROM organization_branches b
                    LEFT JOIN organization o ON o.organization_number = b.organization_number
                    LEFT JOIN users u ON u.id = b.created_by
                    WHERE b.organization_number = ? AND ISNULL(b.is_deleted, 0) = 0
                    ORDER BY b.branch_number
                    """,
                    (organization_number,),
                ).fetchall()
            else:
                rows = db.execute(
                    """
                    SELECT b.*, o.organization_name, u.username AS created_by_username
                    FROM organization_branches b
                    LEFT JOIN organization o ON o.organization_number = b.organization_number
                    LEFT JOIN users u ON u.id = b.created_by
                    WHERE ISNULL(b.is_deleted, 0) = 0
                    ORDER BY b.organization_number, b.branch_number
                    """
                ).fetchall()
            return [dict(row) for row in rows]

    @router.post("/api/organization-branches", status_code=201)
    def create_branch(item: BranchCreate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            org = db.execute(
                "SELECT id FROM organization WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                (item.organization_number,),
            ).fetchone()
            if not org:
                raise HTTPException(404, "Organization not found")
            next_id = next_sequential_id(db, "organization_branches")
            branch_number = item.branch_number or next_id
            existing = db.execute(
                "SELECT id FROM organization_branches WHERE branch_number = ? AND ISNULL(is_deleted, 0) = 0",
                (branch_number,),
            ).fetchone()
            if existing:
                raise HTTPException(409, "Branch number already exists")
            created_by = current_user.get("id")
            db.execute("SET IDENTITY_INSERT organization_branches ON")
            try:
                db.execute(
                    """
                    INSERT INTO organization_branches (
                        id, organization_number, branch_name, branch_number,
                        branch_location, branch_address, created_at, created_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        next_id,
                        item.organization_number,
                        item.branch_name.strip(),
                        branch_number,
                        (item.branch_location or "").strip() or None,
                        (item.branch_address or "").strip() or None,
                        datetime.now(timezone.utc),
                        created_by,
                    ),
                )
            finally:
                db.execute("SET IDENTITY_INSERT organization_branches OFF")
            reseed_identity(db, "organization_branches")
            audit(db, current_user["username"], "organization.branch.create", "organization_branch", next_id, str(branch_number))
            db.commit()
            row = db.execute(
                "SELECT * FROM organization_branches WHERE id = ?", (next_id,)
            ).fetchone()
            return dict(row)

    @router.patch("/api/organization-branches/{branch_id}")
    def update_branch(branch_id: int, item: BranchUpdate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            branch = db.execute(
                "SELECT id, organization_number FROM organization_branches WHERE id = ? AND ISNULL(is_deleted, 0) = 0",
                (branch_id,),
            ).fetchone()
            if not branch:
                raise HTTPException(404, "Branch not found")
            org_number = item.organization_number if item.organization_number is not None else branch["organization_number"]
            org = db.execute(
                "SELECT id FROM organization WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                (org_number,),
            ).fetchone()
            if not org:
                raise HTTPException(404, "Organization not found")
            db.execute(
                """
                UPDATE organization_branches
                SET organization_number = ?, branch_name = ?, branch_location = ?, branch_address = ?
                WHERE id = ?
                """,
                (
                    org_number,
                    item.branch_name.strip(),
                    (item.branch_location or "").strip() or None,
                    (item.branch_address or "").strip() or None,
                    branch_id,
                ),
            )
            audit(db, current_user["username"], "organization.branch.update", "organization_branch", branch_id)
            db.commit()
            row = db.execute("SELECT * FROM organization_branches WHERE id = ?", (branch_id,)).fetchone()
            return dict(row)

    @router.delete("/api/organization-branches/{branch_id}")
    def delete_branch(branch_id: int, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            branch = db.execute(
                "SELECT id, branch_number FROM organization_branches WHERE id = ? AND ISNULL(is_deleted, 0) = 0",
                (branch_id,),
            ).fetchone()
            if not branch:
                raise HTTPException(404, "Branch not found")
            db.execute(
                "UPDATE organization_branches SET is_deleted = 1 WHERE id = ?",
                (branch_id,),
            )
            audit(db, current_user["username"], "organization.branch.soft_delete", "organization_branch", branch_id)
            db.commit()
            return {"message": "Branch deleted"}

    return router
