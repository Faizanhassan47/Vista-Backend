"""User management endpoints (mounted via auth router today)."""

from fastapi import APIRouter


def create_user_router(*_args, **_kwargs) -> APIRouter:
    """Reserved for a dedicated users router; users currently live under auth."""
    return APIRouter(tags=["users"])
