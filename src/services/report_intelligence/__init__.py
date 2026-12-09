"""Report Intelligence — collect, normalize, and narrate verified case evidence.

Phase 2 scaffolding. Reuses Evidence Map / Fusion / Case Intelligence rather than
duplicating review pipelines. Narratives are rule-based and must not invent values.
"""

from src.services.report_intelligence.engine import build_report_context, generate_structured_draft

__all__ = [
    "build_report_context",
    "generate_structured_draft",
]
