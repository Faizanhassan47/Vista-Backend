"""Report request/response schemas."""

from typing import Any, Optional

try:
    from pydantic import BaseModel
except ImportError:  # pragma: no cover
    BaseModel = object  # type: ignore


class ReportDraftOut(BaseModel):
    case_id: int
    content: Optional[Any] = None
