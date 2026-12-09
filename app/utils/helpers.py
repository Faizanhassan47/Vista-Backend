"""Reusable helpers."""

from datetime import datetime, timezone


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def coerce_str(value, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()
