"""Rank correlated evidence regions for pathologist review (Phase 1 stub)."""

from __future__ import annotations

from typing import Any


def rank_regions(regions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Order regions for review.

    Priority: more supporting sources, then disagreement presence, then larger area.
    Does not invent diagnostic scores.
    """
    def sort_key(region: dict[str, Any]):
        bbox = region.get("bbox") or {}
        area = float(bbox.get("width") or 0) * float(bbox.get("height") or 0)
        return (
            -len(region.get("supporting_sources") or []),
            -len(region.get("disagreement") or []),
            -area,
        )

    ranked = sorted(regions, key=sort_key)
    for index, region in enumerate(ranked, start=1):
        region["priority_rank"] = index
        region["region_key"] = f"r{index}"
    return ranked
