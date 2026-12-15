"""
Authentication, User Management, and Session Controller.
Handles:
- /api/auth/login
- /api/auth/logout
- /api/auth/me
- /api/users (CRUD and password resets)
"""

from collections import defaultdict, deque
from contextlib import closing
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from app.core.config import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    COOKIE_SECURE,
    LOGIN_RATE_LIMIT,
    LOGIN_RATE_WINDOW_SECONDS,
    PASSWORD_MIN_LENGTH,
    REFRESH_TOKEN_EXPIRE_DAYS,
    REQUIRE_PASSWORD_COMPLEXITY,
)
from app.core.security import (
    ADMIN_ROLES,
    ASSIGNABLE_USER_ROLES,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_password_hash,
    is_protected_super_admin,
    load_active_user,
    validate_password,
    verify_password,
)


class UserCreate(BaseModel):
    username: str
    display_name: str
    password: str
    role: str
    org_num: int | None = None
    branch_num: int | None = None


class UserStatusUpdate(BaseModel):
    is_active: bool


def create_auth_router(connect, require_roles, get_current_user, audit):
    router = APIRouter()
    login_attempts = defaultdict(deque)
    access_max_age = ACCESS_TOKEN_EXPIRE_MINUTES * 60
    refresh_max_age = REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60

    def is_super_admin(user):
        return user.get("role") == "Super Administrator" or is_protected_super_admin(user.get("username"))

    def allowed_managed_roles(user):
        if is_super_admin(user): 
            return set(ASSIGNABLE_USER_ROLES)
        return {"Laboratory Manager", "Pathologist"}

    def issue_session_cookies(response: Response, username: str, role: str, *, rotate_refresh: bool = True):
        access_token = create_access_token(data={"sub": username, "role": role})
        response.set_cookie(
            key="access_token",
            value=access_token,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
            max_age=access_max_age,
            path="/",
        )
        if rotate_refresh:
            refresh_token = create_refresh_token(data={"sub": username, "role": role})
            response.set_cookie(
                key="refresh_token",
                value=refresh_token,
                httponly=True,
                secure=COOKIE_SECURE,
                samesite="lax",
                max_age=refresh_max_age,
                path="/",
            )
        response.set_cookie(
            key="csrf_token",
            value=secrets.token_urlsafe(32),
            httponly=False,
            secure=COOKIE_SECURE,
            samesite="lax",
            max_age=access_max_age,
            path="/",
        )

    def clear_session_cookies(response: Response):
        response.delete_cookie("access_token", path="/")
        response.delete_cookie("refresh_token", path="/")
        response.delete_cookie("csrf_token", path="/")

    # --- Authentication Endpoints ---

    @router.get("/api/auth/password-policy")
    def password_policy():
        """Returns non-sensitive password requirements for client-side guidance.

        The server validates every password independently; this endpoint only
        prevents the administration UI from presenting a weaker policy.
        """
        return {
            "min_length": PASSWORD_MIN_LENGTH,
            "require_letter_and_number": REQUIRE_PASSWORD_COMPLEXITY,
        }

    @router.post("/api/auth/login")
    def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
        client_key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        attempts = login_attempts[client_key]
        while attempts and now - attempts[0] > LOGIN_RATE_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= LOGIN_RATE_LIMIT:
            raise HTTPException(status_code=429, detail="Too many login attempts. Try again shortly.")

        with closing(connect()) as db:
            user = db.execute("SELECT * FROM users WHERE username = ?", (form_data.username,)).fetchone()
            if not user or user.get("is_deleted") or not verify_password(form_data.password, user["password_hash"]):
                attempts.append(now)
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
            if not user["is_active"]:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive user")

            attempts.clear()
            db.execute("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = ?", (user["id"],))
            audit(db, user["username"], "auth.login", "user", user["id"])
            db.commit()

            response = Response(content='{"message": "success"}', media_type="application/json")
            issue_session_cookies(response, user["username"], user["role"], rotate_refresh=True)
            return response

    @router.post("/api/auth/refresh")
    def refresh_session(request: Request):
        """Rotate access_token from the HttpOnly refresh_token cookie (used on every reload)."""
        refresh_token = request.cookies.get("refresh_token")
        if not refresh_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

        payload = decode_token(refresh_token, expected_typ="refresh")
        user = load_active_user(payload["sub"])

        response = Response(content='{"message": "refreshed"}', media_type="application/json")
        issue_session_cookies(response, user["username"], user["role"], rotate_refresh=True)
        return response

    @router.post("/api/auth/logout")
    def logout(current_user: dict = Depends(get_current_user)):
        response = Response(content='{"message": "logged out"}', media_type="application/json")
        clear_session_cookies(response)
        with closing(connect()) as db:
            audit(db, current_user["username"], "auth.logout", "user", current_user["id"])
            db.commit()
        return response

    @router.get("/api/auth/me")
    def read_users_me(response: Response, current_user: dict = Depends(get_current_user)):
        response.set_cookie(
            key="csrf_token",
            value=secrets.token_urlsafe(32),
            httponly=False,
            secure=COOKIE_SECURE,
            samesite="lax",
            max_age=access_max_age,
            path="/",
        )
        org_num = current_user.get("org_num")
        branch_num = current_user.get("branch_num")
        organization_name = None
        branch_name = None
        with closing(connect()) as db:
            if org_num is not None:
                org_row = db.execute(
                    """
                    SELECT organization_name
                    FROM organization
                    WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0
                    """,
                    (org_num,),
                ).fetchone()
                if org_row:
                    organization_name = org_row["organization_name"]
            if branch_num is not None:
                if org_num is not None:
                    branch_row = db.execute(
                        """
                        SELECT branch_name
                        FROM organization_branches
                        WHERE branch_number = ? AND organization_number = ? AND ISNULL(is_deleted, 0) = 0
                        """,
                        (branch_num, org_num),
                    ).fetchone()
                else:
                    branch_row = db.execute(
                        """
                        SELECT branch_name
                        FROM organization_branches
                        WHERE branch_number = ? AND ISNULL(is_deleted, 0) = 0
                        """,
                        (branch_num,),
                    ).fetchone()
                if branch_row:
                    branch_name = branch_row["branch_name"]
                elif org_num is not None:
                    # Branch must belong to the user's organization
                    branch_num = None
        return {
            "id": current_user.get("id"),
            "username": current_user["username"],
            "role": current_user["role"],
            "display_name": current_user["display_name"],
            "org_num": org_num,
            "branch_num": branch_num,
            "organization_name": organization_name,
            "branch_name": branch_name,
        }

    # --- User Management Endpoints (Admin Only) ---

    @router.get("/api/users")
    def get_users(current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            query = """
                SELECT u.id, u.username, u.display_name, u.role, u.is_active, u.is_premium,
                       u.created_at, u.last_login, u.org_num, u.branch_num,
                       o.organization_name, b.branch_name
                FROM users u
                LEFT JOIN organization o ON o.organization_number = u.org_num AND ISNULL(o.is_deleted, 0) = 0
                LEFT JOIN organization_branches b ON b.branch_number = u.branch_num AND ISNULL(b.is_deleted, 0) = 0
                WHERE ISNULL(u.is_deleted, 0) = 0
            """
            if not is_super_admin(current_user):
                query += " AND u.role <> 'Super Administrator' AND LOWER(u.username) NOT IN ('etddev', 'etdadmin')"
            query += " ORDER BY u.id"
            users = db.execute(query).fetchall()
            return [dict(u) for u in users]

    @router.post("/api/users")
    def create_user(user: UserCreate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        from app.api.v1.organization_api import next_sequential_id, reseed_identity

        if is_protected_super_admin(user.username) and not is_super_admin(current_user):
            raise HTTPException(
                status_code=403,
                detail="Reserved protected-administrator usernames cannot be created through user management",
            )
        if user.role not in allowed_managed_roles(current_user):
            raise HTTPException(status_code=403, detail="You cannot create an account with this role")
        if is_protected_super_admin(user.username) and user.role not in {"Super Administrator", "System Administrator"}:
            raise HTTPException(
                status_code=400,
                detail="Protected administrator usernames must use an administrator role",
            )
        validate_password(user.password)
        with closing(connect()) as db:
            # Super Administrators are global and are not tied to an organization/branch.
            org_num = None if user.role == "Super Administrator" else user.org_num
            branch_num = None if user.role == "Super Administrator" else user.branch_num
            if current_user.get("role") == "System Administrator" and not is_super_admin(current_user):
                # System Administrators can only create users in their own org/branch.
                org_num = current_user.get("org_num")
                branch_num = current_user.get("branch_num")
                if org_num is None or branch_num is None:
                    raise HTTPException(status_code=400, detail="Your account must have an organization and branch before creating users")
            if user.role != "Super Administrator":
                if org_num is None or branch_num is None:
                    raise HTTPException(status_code=400, detail="Organization and branch are required for this role")
                org = db.execute(
                    "SELECT organization_number FROM organization WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                    (org_num,),
                ).fetchone()
                if not org:
                    raise HTTPException(status_code=400, detail="Organization number is required and must exist")
                branch = db.execute(
                    "SELECT branch_number FROM organization_branches WHERE branch_number = ? AND organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                    (branch_num, org_num),
                ).fetchone()
                if not branch:
                    raise HTTPException(status_code=400, detail="Branch number must belong to the selected organization")
            if user.role == "Super Administrator":
                count = db.execute("SELECT COUNT(*) AS count FROM users WITH (UPDLOCK,HOLDLOCK) WHERE role='Super Administrator' AND ISNULL(is_deleted, 0) = 0").fetchone()["count"]
                if count >= 2:
                    raise HTTPException(status_code=409, detail="A maximum of two Super Administrators is allowed")
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? AND ISNULL(is_deleted, 0) = 0",
                (user.username,),
            ).fetchone()
            if existing:
                raise HTTPException(status_code=400, detail="Username already exists")

            hashed = get_password_hash(user.password)
            try:
                next_id = next_sequential_id(db, "users")
                db.execute("SET IDENTITY_INSERT users ON")
                try:
                    db.execute(
                        """
                        INSERT INTO users (id, username, display_name, role, password_hash, org_num, branch_num)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (next_id, user.username, user.display_name, user.role, hashed, org_num, branch_num),
                    )
                finally:
                    db.execute("SET IDENTITY_INSERT users OFF")
                reseed_identity(db, "users")
                audit(db, current_user["username"], "user.create", "user", next_id, user.role)
                db.commit()
                return {
                    "id": next_id,
                    "username": user.username,
                    "display_name": user.display_name,
                    "role": user.role,
                    "org_num": org_num,
                    "branch_num": branch_num,
                }
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(status_code=500, detail="Could not create user")

    @router.delete("/api/users/{user_id}")
    def delete_user(user_id: int, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            target = db.execute(
                "SELECT id, username, role FROM users WHERE id = ? AND ISNULL(is_deleted, 0) = 0",
                (user_id,),
            ).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User not found")
            if target["id"] == current_user["id"]:
                raise HTTPException(status_code=400, detail="You cannot delete your own account")
            if target["role"] in {"Super Administrator", "System Administrator"} and not is_super_admin(current_user):
                raise HTTPException(status_code=403, detail="Only a Super Administrator may delete administrator accounts")

            count_row = db.execute(
                "SELECT COUNT(*) as cnt FROM users WHERE ISNULL(is_deleted, 0) = 0"
            ).fetchone()
            if count_row and count_row["cnt"] <= 1:
                raise HTTPException(status_code=400, detail="Cannot delete the last remaining user")

            # Soft-delete: hide from UI/login but keep the row in the database.
            deleted_username = f"{target['username']}.deleted.{user_id}"
            db.execute(
                """
                UPDATE users
                SET is_deleted = 1, is_active = 0, username = ?
                WHERE id = ?
                """,
                (deleted_username[:255], user_id),
            )
            audit(db, current_user["username"], "user.soft_delete", "user", user_id, target["username"])
            db.commit()
            return {"message": "User deleted successfully"}

    @router.patch("/api/users/{user_id}/role")
    def update_user_role(user_id: int, change: dict, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        requested_role = change.get("role")
        if requested_role not in allowed_managed_roles(current_user):
            raise HTTPException(status_code=403, detail="You cannot assign this role")
        with closing(connect()) as db:
            target = db.execute("SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User not found")
            if target["id"] == current_user["id"]:
                raise HTTPException(status_code=400, detail="You cannot change your own role")
            if target["role"] in {"Super Administrator", "System Administrator"} and not is_super_admin(current_user):
                raise HTTPException(status_code=403, detail="Only a Super Administrator may change administrator roles")
            if requested_role == "Super Administrator" and target["role"] != "Super Administrator":
                count = db.execute("SELECT COUNT(*) AS count FROM users WITH (UPDLOCK,HOLDLOCK) WHERE role='Super Administrator'").fetchone()["count"]
                if count >= 2:
                    raise HTTPException(status_code=409, detail="A maximum of two Super Administrators is allowed")

            if target["role"] == "System Administrator" and change["role"] != "System Administrator":
                count_row = db.execute(
                    "SELECT COUNT(*) as cnt FROM users WHERE role = 'System Administrator'"
                ).fetchone()
                if count_row and count_row["cnt"] <= 1:
                    raise HTTPException(status_code=400, detail="Cannot demote the last System Administrator")

            db.execute("UPDATE users SET role = ? WHERE id = ?", (requested_role, user_id))
            audit(db, current_user["username"], "user.role_change", "user", user_id, requested_role)
            db.commit()
        return {"message": "Role updated", "role": requested_role}

    @router.patch("/api/users/{user_id}/status")
    def update_user_status(user_id: int, change: UserStatusUpdate, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        with closing(connect()) as db:
            target = db.execute("SELECT id, username, role FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User not found")
            if target["id"] == current_user["id"] and not change.is_active:
                raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
            if (is_protected_super_admin(target["username"]) or target["role"] in {"Super Administrator", "System Administrator"}) and not is_super_admin(current_user):
                raise HTTPException(status_code=403, detail="Only a Super Administrator may change administrator account status")
            if not is_super_admin(current_user) and target["role"] not in allowed_managed_roles(current_user):
                raise HTTPException(status_code=403, detail="You cannot change this account status")
            db.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if change.is_active else 0, user_id))
            audit(db, current_user["username"], "user.status_change", "user", user_id, f"is_active={change.is_active}")
            db.commit()
        return {"message": "User status updated", "is_active": change.is_active}

    @router.patch("/api/users/{user_id}/password")
    def reset_user_password(user_id: int, change: dict, current_user: dict = Depends(require_roles(ADMIN_ROLES))):
        new_password = change.get("password")
        validate_password(new_password)
        with closing(connect()) as db:
            target = db.execute("SELECT id,role FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="User not found")
            if target["role"] == "Super Administrator" and not is_super_admin(current_user):
                raise HTTPException(status_code=403, detail="Only a Super Administrator may reset Super Administrator passwords")

            hashed = get_password_hash(new_password)
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hashed, user_id))
            audit(db, current_user["username"], "user.password_reset", "user", user_id)
            db.commit()
        return {"message": "Password reset successfully"}

    return router
