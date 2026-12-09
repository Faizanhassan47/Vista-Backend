"""Align AI geometries to slide level-0 pixel coordinates and attach MPP metadata."""

from __future__ import annotations

from typing import Any


COORDINATE_SYSTEM = "level_0_pixels"


def roi_local_to_level0(x: float, y: float, roi_x: float = 0, roi_y: float = 0) -> tuple[float, float]:
    """Convert ROI-local pixel coordinates to absolute level-0 slide coordinates."""
    return float(x) + float(roi_x or 0), float(y) + float(roi_y or 0)


def point_geometry(x: float, y: float) -> dict[str, Any]:
    return {"type": "point", "x": float(x), "y": float(y)}


def bbox_geometry(x: float, y: float, width: float, height: float) -> dict[str, Any]:
    return {
        "type": "bbox",
        "x": float(x),
        "y": float(y),
        "width": float(width),
        "height": float(height),
    }


def polygon_geometry(rings: list[list[list[float]]]) -> dict[str, Any]:
    return {"type": "polygon", "rings": rings}


def geometry_center(geometry: dict[str, Any] | None) -> tuple[float, float] | None:
    if not geometry:
        return None
    gtype = geometry.get("type")
    if gtype == "point":
        return float(geometry["x"]), float(geometry["y"])
    if gtype == "bbox":
        return (
            float(geometry["x"]) + float(geometry["width"]) / 2.0,
            float(geometry["y"]) + float(geometry["height"]) / 2.0,
        )
    if gtype == "polygon":
        rings = geometry.get("rings") or []
        if not rings or not rings[0]:
            return None
        xs = [float(p[0]) for p in rings[0] if len(p) >= 2]
        ys = [float(p[1]) for p in rings[0] if len(p) >= 2]
        if not xs:
            return None
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return None


def geometry_bbox(geometry: dict[str, Any] | None) -> dict[str, float] | None:
    if not geometry:
        return None
    gtype = geometry.get("type")
    if gtype == "point":
        x, y = float(geometry["x"]), float(geometry["y"])
        return {"x": x, "y": y, "width": 1.0, "height": 1.0}
    if gtype == "bbox":
        return {
            "x": float(geometry["x"]),
            "y": float(geometry["y"]),
            "width": float(geometry["width"]),
            "height": float(geometry["height"]),
        }
    if gtype == "polygon":
        rings = geometry.get("rings") or []
        pts = [p for ring in rings for p in ring if len(p) >= 2]
        if not pts:
            return None
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return {
            "x": min_x,
            "y": min_y,
            "width": max(1.0, max_x - min_x),
            "height": max(1.0, max_y - min_y),
        }
    return None


def ensure_level0_point(
    x: float,
    y: float,
    *,
    coordinate_system: str | None = None,
    roi_x: float = 0,
    roi_y: float = 0,
) -> dict[str, Any]:
    """Return a level-0 point geometry, offsetting ROI-local points when needed."""
    system = (coordinate_system or COORDINATE_SYSTEM).lower()
    if system in {"roi_local", "roi", "roi_pixels"}:
        x, y = roi_local_to_level0(x, y, roi_x, roi_y)
    return point_geometry(x, y)


def attach_slide_context(
    provenance: dict[str, Any] | None,
    *,
    slide_id: int,
    mpp_x: float | None = None,
    mpp_y: float | None = None,
    image_version: int | None = None,
    coordinate_system: str = COORDINATE_SYSTEM,
) -> dict[str, Any]:
    payload = dict(provenance or {})
    payload.update(
        {
            "slide_id": slide_id,
            "coordinate_system": coordinate_system,
            "mpp_x": mpp_x,
            "mpp_y": mpp_y,
            "image_version": image_version,
        }
    )
    return payload


def bboxes_intersect(a: dict[str, float], b: dict[str, float], pad: float = 0.0) -> bool:
    return not (
        a["x"] + a["width"] + pad < b["x"]
        or b["x"] + b["width"] + pad < a["x"]
        or a["y"] + a["height"] + pad < b["y"]
        or b["y"] + b["height"] + pad < a["y"]
    )


def centers_within(a: tuple[float, float], b: tuple[float, float], radius: float) -> bool:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return (dx * dx + dy * dy) <= (radius * radius)
