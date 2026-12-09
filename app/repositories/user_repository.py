"""User table access."""

from contextlib import closing
from app.database.connection import connect


def get_user_by_username(username: str):
    with closing(connect()) as db:
        return db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()


def list_users():
    with closing(connect()) as db:
        return list(db.execute("SELECT id, username, role, display_name, status FROM users"))
