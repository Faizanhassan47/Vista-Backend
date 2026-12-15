"""Spatially associate multi-model findings and flag heuristic disagreements."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .coordinate_mapper import (
    bboxes_intersect,
    centers_within,
    geometry_bbox,
    geometry_center,
)
from .result_collector import CAMELYON, GRANDQC, HOVERNET, MITOTIC_DETECTION

DEFAULT_CELL_SIZE = 256
DEFAULT_ASSOCIATION_RADIUS = 128.0
HIGH_TUMOR_SCORE = 0.5
NEOPLASTIC_LABELS = {"neoplastic", "tumor", "malignant"}


def _cell_key(x: float, y: float, cell_size: int) -> tuple[int, int]:
    return int(x // cell_size), int(y // cell_size)


def _neighbor_cells(cx: int, cy: int) -> list[tuple[int, int]]:
    return [(cx + dx, cy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]


def _union_bbox(boxes: list[dict[str, float]]) -> dict[str, float]:
    min_x = min(b["x"] for b in boxes)
    min_y = min(b["y"] for b in boxes)
    max_x = max(b["x"] + b["width"] for b in boxes)
    max_y = max(b["y"] + b["height"] for b in boxes)
    return {
        "x": min_x,
        "y": min_y,
        "width": max(1.0, max_x - min_x),
        "height": max(1.0, max_y - min_y),
    }


def _is_neoplastic(finding: dict[str, Any]) -> bool:
    label = str(finding.get("label") or "").strip().lower()
    return label in NEOPLASTIC_LABELS


class CorrelationEngine:
    """Build evidence regions from co-located findings without blending confidences."""

    def __init__(
        self,
        *,
        cell_size: int = DEFAULT_CELL_SIZE,
        association_radius: float = DEFAULT_ASSOCIATION_RADIUS,
        high_tumor_score: float = HIGH_TUMOR_SCORE,
    ):
        self.cell_size = max(32, int(cell_size))
        self.association_radius = float(association_radius)
        self.high_tumor_score = float(high_tumor_score)

    def correlate(self, findings: list[dict[str, Any]], missing_models: list[str] | None = None) -> dict[str, Any]:
        indexed: dict[tuple[int, int], list[int]] = defaultdict(list)
        centers: list[tuple[float, float] | None] = []
        boxes: list[dict[str, float] | None] = []

        for index, finding in enumerate(findings):
            center = geometry_center(finding.get("geometry"))
            box = geometry_bbox(finding.get("geometry"))
            centers.append(center)
            boxes.append(box)
            if center is not None:
                indexed[_cell_key(center[0], center[1], self.cell_size)].append(index)

        parent = list(range(len(findings)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i: int, j: int) -> None:
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[rj] = ri

        for index, finding in enumerate(findings):
            center = centers[index]
            box = boxes[index]
            if center is None:
                continue
            cx, cy = _cell_key(center[0], center[1], self.cell_size)
            for cell in _neighbor_cells(cx, cy):
                for other in indexed.get(cell, []):
                    if other <= index:
                        continue
                    other_center = centers[other]
                    other_box = boxes[other]
                    if other_center is None:
                        continue
                    linked = centers_within(center, other_center, self.association_radius)
                    if not linked and box and other_box:
                        linked = bboxes_intersect(box, other_box, pad=self.association_radius / 2.0)
                    if linked:
                        union(index, other)

        groups: dict[int, list[int]] = defaultdict(list)
        for index in range(len(findings)):
            groups[find(index)].append(index)

        regions = []
        for rank_offset, (_, members) in enumerate(sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))):
            member_findings = [findings[i] for i in members]
            member_boxes = [boxes[i] for i in members if boxes[i] is not None]
            if not member_boxes:
                continue
            bbox = _union_bbox(member_boxes)
            supporting_sources = sorted({f["source"] for f in member_findings})
            # Preserve per-source confidences; never average across models.
            confidences_by_source: dict[str, list[float]] = defaultdict(list)
            for finding in member_findings:
                if finding.get("confidence") is not None:
                    confidences_by_source[finding["source"]].append(float(finding["confidence"]))
            source_confidence_summary = {
                source: {
                    "count": len(values),
                    "min": min(values),
                    "max": max(values),
                    "note": "Source-native scores only; not a fused diagnostic probability.",
                }
                for source, values in confidences_by_source.items()
            }

            disagreements = self._disagreements(member_findings)
            regions.append(
                {
                    "region_key": f"r{rank_offset + 1}",
                    "priority_rank": rank_offset + 1,
                    "bbox": {
                        "x": int(round(bbox["x"])),
                        "y": int(round(bbox["y"])),
                        "width": int(round(bbox["width"])),
                        "height": int(round(bbox["height"])),
                    },
                    "supporting_sources": supporting_sources,
                    "source_confidence_summary": source_confidence_summary,
                    "disagreement": disagreements,
                    "evidence": [
                        {
                            "feature_code": f["source"],
                            "source_analysis_id": f.get("analysis_id") or f.get("qc_analysis_id"),
                            "finding_kind": f["kind"],
                            "label": f.get("label"),
                            "confidence": f.get("confidence"),
                            "geometry": f.get("geometry"),
                            "provenance": f.get("provenance"),
                        }
                        for f in member_findings
                    ],
                    "notes": {
                        "missing_models_at_fusion": list(missing_models or []),
                        "research_only": True,
                    },
                }
            )

        return {
            "region_count": len(regions),
            "regions": regions,
            "parameters": {
                "cell_size": self.cell_size,
                "association_radius": self.association_radius,
                "high_tumor_score": self.high_tumor_score,
            },
        }

    def _disagreements(self, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        flags = []
        has_high_tumor = any(
            f["source"] == CAMELYON
            and f.get("confidence") is not None
            and float(f["confidence"]) >= self.high_tumor_score
            for f in findings
        )
        has_qc = any(f["source"] == GRANDQC for f in findings)
        has_mitotic = any(f["source"] == MITOTIC_DETECTION for f in findings)
        has_neoplastic = any(f["source"] == HOVERNET and _is_neoplastic(f) for f in findings)
        has_hovernet = any(f["source"] == HOVERNET for f in findings)

        if has_high_tumor and has_qc:
            flags.append(
                {
                    "code": "tumor_over_qc_artifact",
                    "message": "High CAMELYON tumor score overlaps a GrandQC artifact region; review carefully.",
                }
            )
        if has_mitotic and has_hovernet and not has_neoplastic:
            flags.append(
                {
                    "code": "mitotic_without_neoplastic_support",
                    "message": "Mitotic candidate present without nearby neoplastic HoVer-Net nuclei in this region.",
                }
            )
        if has_mitotic and not has_hovernet:
            flags.append(
                {
                    "code": "mitotic_without_hovernet_context",
                    "message": "Mitotic candidate has no HoVer-Net nuclei co-located for morphological context.",
                }
            )
        return flags
