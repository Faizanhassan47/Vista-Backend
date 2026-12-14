"""Compatibility shim — prefer ``app.services.export``."""

from app.services.export import export

__all__ = ["export"]
