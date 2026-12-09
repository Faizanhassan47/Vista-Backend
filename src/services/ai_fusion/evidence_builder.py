"""Build provenance bundles for Fusion evidence panels (Phase 1 stub)."""

from __future__ import annotations

from typing import Any


def build_run_summary(
    *,
    sources: list[dict[str, Any]],
    regions: list[dict[str, Any]],
    missing_models: list[str],
    context: dict[str, Any],
    parameters: dict[str, Any],
) -> dict[str, Any]:
    return {
        "present_source_count": len(sources),
        "region_count": len(regions),
        "missing_models": list(missing_models or []),
        "coordinate_system": context.get("coordinate_system"),
        "mpp_x": context.get("mpp_x"),
        "mpp_y": context.get("mpp_y"),
        "image_version": context.get("image_version"),
        "parameters": parameters,
        "disclaimer": (
            "Research Use Only — Not for Clinical Diagnosis. "
            "Fusion correlates existing model outputs; it does not average unrelated "
            "confidences or produce a validated diagnostic probability."
        ),
    }
