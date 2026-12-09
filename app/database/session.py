"""DB session helpers."""

from contextlib import closing
from app.database.connection import connect


def get_connection():
    """Open a DB connection (caller should close / use as context)."""
    return connect()


def db_session():
    """Context manager yielding a DictCursor-compatible connection wrapper."""
    return closing(connect())
