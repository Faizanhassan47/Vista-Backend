"""Auth URL map — mounts authentication endpoints via the auth controller/router."""

from src.controllers.auth_controller import create_auth_router

__all__ = ["create_auth_router"]
