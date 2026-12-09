"""Report model placeholders (SQL Server tables remain source of truth)."""

from typing import Any, Optional


class ReportRecord:
    """Lightweight in-memory report shape used by services/schemas."""

    def __init__(
        self,
        id: Optional[int] = None,
        case_id: Optional[int] = None,
        content: Any = None,
        status: str = "draft",
    ):
        self.id = id
        self.case_id = case_id
        self.content = content
        self.status = status
