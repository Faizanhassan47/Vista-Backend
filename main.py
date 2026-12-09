"""
Application entry point.

    uvicorn main:app --reload
"""

from app import app

__all__ = ["app"]
