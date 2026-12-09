"""
Auth controller layer.

Existing handlers live in `src.routes.auth_api.create_auth_router`.
New auth endpoints should call into services from here, then be wired by
`src.routes.auth_routes`.
"""

from src.routes.auth_api import create_auth_router

__all__ = ["create_auth_router"]
