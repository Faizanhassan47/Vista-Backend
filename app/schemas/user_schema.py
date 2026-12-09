"""User request/response schemas (extend as endpoints adopt Pydantic)."""

from typing import Optional

try:
    from pydantic import BaseModel, Field
except ImportError:  # pragma: no cover
    BaseModel = object  # type: ignore
    Field = None  # type: ignore


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    display_name: Optional[str] = None


class LoginRequest(BaseModel):
    username: str
    password: str
