"""Orchestrate collect → correlate → rank for a slide's existing AI results."""

from __future__ import annotations

from typing import Any, Callable

from .correlation_engine import CorrelationEngine
from .evidence_builder import build_run_summary
from .fusion_repository import FusionRepository
from .prioritization import apply_qc_and_coverage_notes
from .result_collector import ResultCollector
from .roi_generator import rank_regions

FUSION_DISCLAIMER = (
    "Research Use Only — Not for Clinical Diagnosis. "
    "Fusion correlates existing model outputs; it does not average unrelated "
    "confidences or produce a validated diagnostic probability."
)


class FusionEngine:
    def __init__(self, connect_func: Callable):
        self.connect = connect_func
        self.collector = ResultCollector(connect_func)
        self.correlator = CorrelationEngine()
        self.repository = FusionRepository(connect_func)

    def run_ephemeral(self, slide_id: int) -> dict[str, Any]:
        collected = self.collector.collect(slide_id)
        correlated = self.correlator.correlate(
            collected["findings"],
            missing_models=collected["missing_models"],
        )
        regions = rank_regions(correlated.get("regions") or [])
        regions = apply_qc_and_coverage_notes(regions, collected["missing_models"])
        summary = build_run_summary(
            sources=collected["sources"],
            regions=regions,
            missing_models=collected["missing_models"],
            context=collected["context"],
            parameters=correlated.get("parameters") or {},
        )
        summary["disclaimer"] = FUSION_DISCLAIMER
        return {
            "slide_id": collected["slide_id"],
            "case_id": collected["case_id"],
            "status": "Completed",
            "persisted": False,
            "persistence_mode": "ephemeral",
            "tables_available": self.repository.available(),
            "fusion_id": None,
            "context": collected["context"],
            "sources": collected["sources"],
            "missing_models": collected["missing_models"],
            "present_models": collected["present_models"],
            "finding_count": len(collected["findings"]),
            "regions": regions,
            "parameters": correlated.get("parameters") or {},
            "summary": summary,
            "disclaimer": FUSION_DISCLAIMER,
        }

    def run(self, slide_id: int, requested_by: str, *, persist: bool = True) -> dict[str, Any]:
        payload = self.run_ephemeral(slide_id)
        tables_available = self.repository.available()
        payload["tables_available"] = tables_available

        if not persist:
            payload["persisted"] = False
            payload["persistence_mode"] = "ephemeral"
            payload["persistence_note"] = "Caller requested ephemeral fusion (persist=false)."
            return payload

        if not tables_available:
            payload["persisted"] = False
            payload["persistence_mode"] = "ephemeral"
            payload["persistence_note"] = (
                "Persistence was requested, but ai_fusion_* tables are not available. "
                "Result is a temporary calculation only and will not survive restart. "
                "Apply backend/sql/ai_fusion_migration.sql on an isolated development database first."
            )
            return payload

        try:
            fusion_id = self.repository.save_run(payload, requested_by)
        except Exception as exc:
            payload["persisted"] = False
            payload["persistence_mode"] = "ephemeral"
            payload["persistence_note"] = (
                "Persistence was requested and tables appear present, but saving the fusion run failed. "
                f"Result is temporary only. Error: {exc}"
            )
            return payload

        if fusion_id is None:
            payload["persisted"] = False
            payload["persistence_mode"] = "ephemeral"
            payload["persistence_note"] = (
                "Persistence was requested and tables appear present, but saving the fusion run failed. "
                "Result is temporary only."
            )
            return payload

        payload["fusion_id"] = fusion_id
        payload["persisted"] = True
        payload["persistence_mode"] = "persisted"
        payload["persistence_note"] = "Fusion run saved to ai_fusion_runs."
        return payload
