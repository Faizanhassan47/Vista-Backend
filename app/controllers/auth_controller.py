"""Auth controller — delegates to auth route factory."""

from app.api.v1.auth_api import create_auth_router

__all__ = ["create_auth_router"]
