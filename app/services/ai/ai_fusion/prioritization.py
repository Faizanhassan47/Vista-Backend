"""Future prioritization heuristics for Fusion ROIs (Phase 1 stub)."""

from __future__ import annotations

from typing import Any


def apply_qc_and_coverage_notes(regions: list[dict[str, Any]], missing_models: list[str]) -> list[dict[str, Any]]:
    """Annotate regions with coverage gaps; does not drop findings."""
    for region in regions:
        notes = dict(region.get("notes") or {})
        notes["missing_models_at_fusion"] = list(missing_models or [])
        if missing_models:
            notes["coverage"] = "incomplete_model_set"
        region["notes"] = notes
    return regions
