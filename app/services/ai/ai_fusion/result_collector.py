"""Load completed AI analyses and normalize them into FusionFinding records."""

from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

from .coordinate_mapper import (
    COORDINATE_SYSTEM,
    attach_slide_context,
    bbox_geometry,
    ensure_level0_point,
    point_geometry,
    polygon_geometry,
    roi_local_to_level0,
)

HOVERNET = "HOVERNET"
MITOTIC_DETECTION = "MITOTIC_DETECTION"
CAMELYON = "CAMELYON_TUMOR_DETECTION"
GRANDQC = "SLIDE_QUALITY_CONTROL"

EXPECTED_MODELS = (HOVERNET, MITOTIC_DETECTION, CAMELYON, GRANDQC)

KONGNET_MODEL_NAME = "KongNet-Det"
CAMELYON_MODEL_NAME = "MONAI pathology_tumor_detection"


def _loads(value: Any, default: Any):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and not value.strip():
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _feature_code_from_ai_row(row: dict[str, Any], summary: dict[str, Any]) -> str:
    code = summary.get("feature_code")
    if code in EXPECTED_MODELS:
        return code
    model_name = str(row.get("model_name") or "")
    if model_name == KONGNET_MODEL_NAME or "kongnet" in model_name.lower():
        return MITOTIC_DETECTION
    if model_name == CAMELYON_MODEL_NAME or "camelyon" in model_name.lower() or "pathology_tumor" in model_name.lower():
        return CAMELYON
    return HOVERNET


def _status_completed(status: Any) -> bool:
    return str(status or "").strip().lower() in {"completed", "complete", "succeeded", "success"}


def parse_hovernet_findings(row: dict[str, Any], summary: dict[str, Any], predictions: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    nuclei = predictions
    if isinstance(predictions, dict) and "nuclei" in predictions:
        nuclei = predictions["nuclei"]
    if not isinstance(nuclei, dict):
        return findings
    roi_x = float(row.get("roi_x") or 0)
    roi_y = float(row.get("roi_y") or 0)
    for nid, nucleus in nuclei.items():
        if not isinstance(nucleus, dict):
            continue
        centroid = nucleus.get("centroid")
        geometry = None
        contour = nucleus.get("contour")
        if isinstance(contour, list) and contour:
            # Contours are already level-0 in VISTA viewer contract.
            ring = [[float(p[0]), float(p[1])] for p in contour if isinstance(p, (list, tuple)) and len(p) >= 2]
            if ring:
                geometry = polygon_geometry([ring])
        if geometry is None and isinstance(centroid, (list, tuple)) and len(centroid) >= 2:
            geometry = point_geometry(float(centroid[0]), float(centroid[1]))
        elif geometry is None:
            roi_centroid = nucleus.get("roi_centroid")
            if isinstance(roi_centroid, (list, tuple)) and len(roi_centroid) >= 2:
                x, y = roi_local_to_level0(roi_centroid[0], roi_centroid[1], roi_x, roi_y)
                geometry = point_geometry(x, y)
        if geometry is None:
            continue
        findings.append(
            {
                "source": HOVERNET,
                "analysis_id": int(row["id"]),
                "qc_analysis_id": None,
                "model_name": row.get("model_name"),
                "model_version": row.get("model_version"),
                "kind": "nucleus",
                "label": nucleus.get("type") or nucleus.get("label") or "nucleus",
                "confidence": _as_float(nucleus.get("type_prob")),
                "geometry": geometry,
                "provenance": _with_context(
                    {
                        "feature_code": HOVERNET,
                        "nucleus_id": str(nid),
                        "roi": {
                            "x": row.get("roi_x"),
                            "y": row.get("roi_y"),
                            "width": row.get("roi_width"),
                            "height": row.get("roi_height"),
                            "level": row.get("roi_level", 0),
                        },
                        "type_id": nucleus.get("type_id"),
                    },
                    context,
                ),
            }
        )
    return findings


def parse_kongnet_findings(row: dict[str, Any], summary: dict[str, Any], predictions: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    detections = predictions.get("detections") if isinstance(predictions, dict) else None
    if detections is None and isinstance(predictions, list):
        detections = predictions
    if not isinstance(detections, list):
        return findings
    roi_x = float(row.get("roi_x") or 0)
    roi_y = float(row.get("roi_y") or 0)
    for index, detection in enumerate(detections):
        if not isinstance(detection, dict):
            continue
        center = (
            detection.get("center_level0")
            or detection.get("centroid_level0")
            or detection.get("level0")
        )
        x = y = None
        if isinstance(center, dict):
            x = center.get("x")
            y = center.get("y")
        elif isinstance(center, (list, tuple)) and len(center) >= 2:
            x, y = center[0], center[1]
        if x is None or y is None:
            x = detection.get("slide_x", detection.get("x_level0", detection.get("center_x", detection.get("x"))))
            y = detection.get("slide_y", detection.get("y_level0", detection.get("center_y", detection.get("y"))))
        if x is None or y is None:
            roi_coords = detection.get("roi_coordinates") or {}
            if isinstance(roi_coords, dict) and roi_coords.get("x") is not None and roi_coords.get("y") is not None:
                geometry = ensure_level0_point(
                    roi_coords["x"],
                    roi_coords["y"],
                    coordinate_system="roi_local",
                    roi_x=roi_x,
                    roi_y=roi_y,
                )
            else:
                continue
        else:
            geometry = point_geometry(float(x), float(y))
        findings.append(
            {
                "source": MITOTIC_DETECTION,
                "analysis_id": int(row["id"]),
                "qc_analysis_id": None,
                "model_name": row.get("model_name"),
                "model_version": row.get("model_version"),
                "kind": "mitotic_candidate",
                "label": "mitotic_candidate",
                "confidence": _as_float(detection.get("score", detection.get("probability", detection.get("confidence")))),
                "geometry": geometry,
                "provenance": _with_context(
                    {
                        "feature_code": MITOTIC_DETECTION,
                        "detection_id": detection.get("id", index),
                        "roi": {
                            "x": row.get("roi_x"),
                            "y": row.get("roi_y"),
                            "width": row.get("roi_width"),
                            "height": row.get("roi_height"),
                            "level": row.get("roi_level", 0),
                        },
                    },
                    context,
                ),
            }
        )
    return findings


def parse_camelyon_findings(row: dict[str, Any], summary: dict[str, Any], predictions: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    patches = predictions.get("patches") if isinstance(predictions, dict) else None
    patch_size = int((predictions or {}).get("patch_size") or summary.get("patch_size") or 224)
    if isinstance(patches, dict):
        iterable = patches.items()
    elif isinstance(patches, list):
        iterable = enumerate(patches)
    else:
        # Fall back to ROI bbox as a single tumor-region placeholder with no patch scores.
        findings.append(
            {
                "source": CAMELYON,
                "analysis_id": int(row["id"]),
                "qc_analysis_id": None,
                "model_name": row.get("model_name"),
                "model_version": row.get("model_version"),
                "kind": "tumor_patch",
                "label": "camelyon_roi",
                "confidence": _as_float(summary.get("max_score") or summary.get("mean_score")),
                "geometry": bbox_geometry(
                    float(row.get("roi_x") or 0),
                    float(row.get("roi_y") or 0),
                    float(row.get("roi_width") or 1),
                    float(row.get("roi_height") or 1),
                ),
                "provenance": _with_context(
                    {
                        "feature_code": CAMELYON,
                        "note": "No patch grid in predictions_json; ROI bbox used.",
                        "roi": {
                            "x": row.get("roi_x"),
                            "y": row.get("roi_y"),
                            "width": row.get("roi_width"),
                            "height": row.get("roi_height"),
                        },
                    },
                    context,
                ),
            }
        )
        return findings

    for key, patch in iterable:
        if not isinstance(patch, dict):
            continue
        x = patch.get("x", patch.get("x_level0", patch.get("left")))
        y = patch.get("y", patch.get("y_level0", patch.get("top")))
        score = _as_float(patch.get("score", patch.get("probability", patch.get("tumor_prob"))))
        width = float(patch.get("width", patch_size))
        height = float(patch.get("height", patch_size))
        if x is None or y is None:
            continue
        findings.append(
            {
                "source": CAMELYON,
                "analysis_id": int(row["id"]),
                "qc_analysis_id": None,
                "model_name": row.get("model_name"),
                "model_version": row.get("model_version"),
                "kind": "tumor_patch",
                "label": "tumor_patch",
                "confidence": score,
                "geometry": bbox_geometry(float(x), float(y), width, height),
                "provenance": _with_context(
                    {
                        "feature_code": CAMELYON,
                        "patch_id": patch.get("id", key),
                        "coordinate_system": predictions.get("coordinate_system") or summary.get("coordinate_system") or COORDINATE_SYSTEM,
                    },
                    context,
                ),
            }
        )
    return findings


def parse_grandqc_findings(row: dict[str, Any], result: dict[str, Any], geojson: dict[str, Any] | None, context: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    features = (geojson or {}).get("features") if isinstance(geojson, dict) else None
    if not isinstance(features, list):
        return findings
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry") or {}
        gtype = geometry.get("type")
        coords = geometry.get("coordinates")
        rings = []
        if gtype == "Polygon" and isinstance(coords, list):
            rings = [[[float(p[0]), float(p[1])] for p in ring if len(p) >= 2] for ring in coords]
        elif gtype == "MultiPolygon" and isinstance(coords, list):
            for polygon in coords:
                for ring in polygon:
                    rings.append([[float(p[0]), float(p[1])] for p in ring if len(p) >= 2])
        if not rings:
            continue
        props = feature.get("properties") or {}
        label = (
            props.get("label")
            or props.get("class_name")
            or props.get("class")
            or props.get("class_id")
            or "qc_artifact"
        )
        findings.append(
            {
                "source": GRANDQC,
                "analysis_id": None,
                "qc_analysis_id": int(row["id"]),
                "model_name": row.get("model_name"),
                "model_version": row.get("model_version"),
                "kind": "qc_polygon",
                "label": str(label),
                "confidence": None,  # GrandQC is mask/polygon based; no inference score in DB
                "geometry": polygon_geometry(rings),
                "provenance": _with_context(
                    {
                        "feature_code": GRANDQC,
                        "feature_index": index,
                        "job_id": row.get("job_id"),
                        "properties": props,
                        "output_files": (result or {}).get("output_files"),
                    },
                    context,
                ),
            }
        )
    return findings


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _with_context(provenance: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Attach slide MPP / version metadata without leaking unrelated context keys."""
    payload = dict(provenance)
    if context.get("case_id") is not None:
        payload["case_id"] = context.get("case_id")
    return attach_slide_context(
        payload,
        slide_id=int(context["slide_id"]),
        mpp_x=context.get("mpp_x"),
        mpp_y=context.get("mpp_y"),
        image_version=context.get("image_version"),
        coordinate_system=context.get("coordinate_system") or COORDINATE_SYSTEM,
    )


def _load_geojson_from_result(result: dict[str, Any]) -> dict[str, Any] | None:
    output_files = (result or {}).get("output_files") or {}
    path_value = output_files.get("geojson") or output_files.get("artifacts_geojson")
    if not path_value:
        return None
    path = Path(path_value)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None


class ResultCollector:
    """Read-only collector for completed model results on a slide."""

    def __init__(self, connect_func: Callable):
        self.connect = connect_func

    def slide_context(self, slide_id: int) -> dict[str, Any]:
        with closing(self.connect()) as db:
            slide = db.execute(
                "SELECT id, case_id, width, height FROM slides WHERE id = ?",
                (slide_id,),
            ).fetchone()
            if not slide:
                raise LookupError(f"Slide {slide_id} not found")
            version = db.execute(
                """
                SELECT TOP 1 version, pixel_size_microns
                FROM image_versions
                WHERE slide_id = ?
                ORDER BY version DESC
                """,
                (slide_id,),
            ).fetchone()
        mpp = None
        image_version = None
        if version:
            image_version = version.get("version")
            mpp = version.get("pixel_size_microns")
        return {
            "slide_id": int(slide["id"]),
            "case_id": int(slide["case_id"]),
            "mpp_x": float(mpp) if mpp is not None else None,
            "mpp_y": float(mpp) if mpp is not None else None,
            "image_version": int(image_version) if image_version is not None else None,
            "coordinate_system": COORDINATE_SYSTEM,
        }

    def list_completed_ai_analyses(self, slide_id: int) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                """
                SELECT id, slide_id, case_id, model_name, model_version, status,
                       roi_x, roi_y, roi_width, roi_height, roi_level,
                       summary_json, predictions_json, created_at, completed_at
                FROM ai_analyses
                WHERE slide_id = ?
                ORDER BY id DESC
                """,
                (slide_id,),
            ).fetchall()
        return [dict(row) for row in rows if _status_completed(row.get("status"))]

    def list_completed_qc_analyses(self, slide_id: int) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            # Table may be absent on some environments.
            exists = db.execute(
                """
                SELECT 1 AS ok
                FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'qc_analyses'
                """
            ).fetchone()
            if not exists:
                return []
            rows = db.execute(
                """
                SELECT id, slide_id, case_id, job_id, model_name, model_version,
                       status, polygon_count, result_json, created_at, completed_at
                FROM qc_analyses
                WHERE slide_id = ?
                ORDER BY id DESC
                """,
                (slide_id,),
            ).fetchall()
        return [dict(row) for row in rows if _status_completed(row.get("status"))]

    def collect(self, slide_id: int) -> dict[str, Any]:
        context = self.slide_context(slide_id)
        ai_rows = self.list_completed_ai_analyses(slide_id)
        qc_rows = self.list_completed_qc_analyses(slide_id)

        latest_by_feature: dict[str, dict[str, Any]] = {}
        findings: list[dict[str, Any]] = []
        sources: list[dict[str, Any]] = []

        for row in ai_rows:
            summary = _loads(row.get("summary_json"), {})
            predictions = _loads(row.get("predictions_json"), {})
            feature_code = _feature_code_from_ai_row(row, summary)
            if feature_code in latest_by_feature:
                continue  # rows are newest-first; keep latest completed per feature
            latest_by_feature[feature_code] = row
            if feature_code == MITOTIC_DETECTION:
                parsed = parse_kongnet_findings(row, summary, predictions, context)
            elif feature_code == CAMELYON:
                parsed = parse_camelyon_findings(row, summary, predictions, context)
            else:
                parsed = parse_hovernet_findings(row, summary, predictions, context)
            findings.extend(parsed)
            sources.append(
                {
                    "feature_code": feature_code,
                    "source_table": "ai_analyses",
                    "source_analysis_id": int(row["id"]),
                    "model_name": row.get("model_name"),
                    "model_version": row.get("model_version"),
                    "finding_count": len(parsed),
                }
            )

        if qc_rows:
            row = qc_rows[0]
            result = _loads(row.get("result_json"), {})
            geojson = _load_geojson_from_result(result)
            parsed = parse_grandqc_findings(row, result, geojson, context)
            latest_by_feature[GRANDQC] = row
            findings.extend(parsed)
            sources.append(
                {
                    "feature_code": GRANDQC,
                    "source_table": "qc_analyses",
                    "source_analysis_id": int(row["id"]),
                    "model_name": row.get("model_name"),
                    "model_version": row.get("model_version"),
                    "finding_count": len(parsed),
                    "geojson_loaded": geojson is not None,
                }
            )

        present = set(latest_by_feature)
        missing_models = [code for code in EXPECTED_MODELS if code not in present]
        return {
            "slide_id": slide_id,
            "case_id": context["case_id"],
            "context": context,
            "sources": sources,
            "findings": findings,
            "missing_models": missing_models,
            "present_models": sorted(present),
        }
