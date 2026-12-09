"""User-related Pydantic models for request/response validation."""

from pydantic import BaseModel, Field


class UserCreate(BaseModel):
    username: str
    display_name: str
    password: str
    role: str


class UserStatusUpdate(BaseModel):
    is_active: bool


class UserPublic(BaseModel):
    username: str
    role: str
    display_name: str = ""
