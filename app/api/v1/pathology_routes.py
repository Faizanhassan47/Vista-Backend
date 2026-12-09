"""Pathology domain routes aggregator."""

from app.api.v1.cases_api import create_cases_router
from app.api.v1.patient_api import create_patient_router
from app.api.v1.annotations_api import create_annotations_router
from app.api.v1.ai_api import create_ai_router
from app.api.v1.grandqc_api import create_grandqc_router
from app.api.v1.ai_evidence_api import create_ai_evidence_router

__all__ = [
    "create_cases_router",
    "create_patient_router",
    "create_annotations_router",
    "create_ai_router",
    "create_grandqc_router",
    "create_ai_evidence_router",
]
