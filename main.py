"""
Compatibility entry point.

Preferred:
    uvicorn src.app:app --reload

This module keeps existing scripts/docs working:
    uvicorn main:app --reload
"""

from src.app import app

__all__ = ["app"]
