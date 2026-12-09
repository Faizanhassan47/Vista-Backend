"""Optional persistence for fusion runs when migration tables exist."""

from __future__ import annotations

import json
from contextlib import closing
from typing import Any, Callable


def fusion_tables_exist(connect_func: Callable) -> bool:
    with closing(connect_func()) as db:
        row = db.execute(
            """
            SELECT 1 AS ok
            FROM INFORMATION_SCHEMA.TABLES
            WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = 'ai_fusion_runs'
            """
        ).fetchone()
    return bool(row)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class FusionRepository:
    def __init__(self, connect_func: Callable):
        self.connect = connect_func

    def available(self) -> bool:
        return fusion_tables_exist(self.connect)

    def save_run(self, payload: dict[str, Any], requested_by: str) -> int | None:
        if not self.available():
            return None
        context = payload.get("context") or {}
        summary = payload.get("summary") or {}
        with closing(self.connect()) as db:
            db.execute(
                """
                INSERT INTO ai_fusion_runs (
                    slide_id, case_id, requested_by, status,
                    coordinate_system, mpp_x, mpp_y, image_version,
                    parameters_json, summary_json, missing_models_json,
                    disclaimer, completed_at
                )
                VALUES (?, ?, ?, 'Completed', ?, ?, ?, ?, ?, ?, ?, ?, SYSUTCDATETIME())
                """,
                (
                    payload["slide_id"],
                    payload["case_id"],
                    requested_by,
                    context.get("coordinate_system") or "level_0_pixels",
                    context.get("mpp_x"),
                    context.get("mpp_y"),
                    context.get("image_version"),
                    _dumps(payload.get("parameters") or {}),
                    _dumps(summary),
                    _dumps(payload.get("missing_models") or []),
                    summary.get("disclaimer")
                    or "Research Use Only — Not for Clinical Diagnosis.",
                ),
            )
            fusion_id = db.execute("SELECT CAST(SCOPE_IDENTITY() AS INT) AS id").fetchone()["id"]

            for source in payload.get("sources") or []:
                db.execute(
                    """
                    INSERT INTO ai_fusion_sources (
                        fusion_id, feature_code, source_table, source_analysis_id,
                        model_name, model_version, finding_count
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fusion_id,
                        source.get("feature_code"),
                        source.get("source_table"),
                        source.get("source_analysis_id"),
                        source.get("model_name"),
                        source.get("model_version"),
                        int(source.get("finding_count") or 0),
                    ),
                )

            for region in payload.get("regions") or []:
                bbox = region.get("bbox") or {}
                db.execute(
                    """
                    INSERT INTO ai_fusion_regions (
                        fusion_id, region_key, priority_rank,
                        bbox_x, bbox_y, bbox_width, bbox_height,
                        supporting_sources_json, disagreement_json, notes_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fusion_id,
                        region.get("region_key"),
                        int(region.get("priority_rank") or 0),
                        int(bbox.get("x") or 0),
                        int(bbox.get("y") or 0),
                        int(bbox.get("width") or 0),
                        int(bbox.get("height") or 0),
                        _dumps(region.get("supporting_sources") or []),
                        _dumps(region.get("disagreement") or []),
                        _dumps(region.get("notes") or {}),
                    ),
                )
                region_id = db.execute("SELECT CAST(SCOPE_IDENTITY() AS INT) AS id").fetchone()["id"]
                for evidence in region.get("evidence") or []:
                    db.execute(
                        """
                        INSERT INTO ai_fusion_region_evidence (
                            region_id, feature_code, source_analysis_id, finding_kind,
                            label, confidence, geometry_json, provenance_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            region_id,
                            evidence.get("feature_code"),
                            evidence.get("source_analysis_id"),
                            evidence.get("finding_kind"),
                            evidence.get("label"),
                            evidence.get("confidence"),
                            _dumps(evidence.get("geometry") or {}),
                            _dumps(evidence.get("provenance") or {}),
                        ),
                    )

            db.commit()
            return int(fusion_id)

    def list_runs(self, slide_id: int) -> list[dict[str, Any]]:
        if not self.available():
            return []
        with closing(self.connect()) as db:
            rows = db.execute(
                """
                SELECT id, slide_id, case_id, requested_by, status,
                       coordinate_system, mpp_x, mpp_y, image_version,
                       created_at, completed_at, disclaimer
                FROM ai_fusion_runs
                WHERE slide_id = ?
                ORDER BY id DESC
                """,
                (slide_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_run(self, fusion_id: int) -> dict[str, Any] | None:
        if not self.available():
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT * FROM ai_fusion_runs WHERE id = ?",
                (fusion_id,),
            ).fetchone()
            if not row:
                return None
            sources = db.execute(
                "SELECT * FROM ai_fusion_sources WHERE fusion_id = ? ORDER BY id",
                (fusion_id,),
            ).fetchall()
            regions = db.execute(
                """
                SELECT * FROM ai_fusion_regions
                WHERE fusion_id = ?
                ORDER BY priority_rank, id
                """,
                (fusion_id,),
            ).fetchall()
        payload = dict(row)
        payload["sources"] = [dict(s) for s in sources]
        payload["regions"] = [dict(r) for r in regions]
        payload["summary"] = json.loads(payload.pop("summary_json") or "{}") if payload.get("summary_json") else {}
        payload["missing_models"] = json.loads(payload.pop("missing_models_json") or "[]") if payload.get("missing_models_json") else []
        payload["parameters"] = json.loads(payload.pop("parameters_json") or "{}") if payload.get("parameters_json") else {}
        return payload

    def get_regions(self, fusion_id: int) -> list[dict[str, Any]]:
        if not self.available():
            return []
        with closing(self.connect()) as db:
            regions = db.execute(
                """
                SELECT * FROM ai_fusion_regions
                WHERE fusion_id = ?
                ORDER BY priority_rank, id
                """,
                (fusion_id,),
            ).fetchall()
            result = []
            for region in regions:
                item = dict(region)
                evidence = db.execute(
                    "SELECT * FROM ai_fusion_region_evidence WHERE region_id = ? ORDER BY id",
                    (item["id"],),
                ).fetchall()
                item["supporting_sources"] = json.loads(item.pop("supporting_sources_json") or "[]")
                item["disagreement"] = json.loads(item.pop("disagreement_json") or "[]")
                item["notes"] = json.loads(item.pop("notes_json") or "{}")
                item["bbox"] = {
                    "x": item.pop("bbox_x"),
                    "y": item.pop("bbox_y"),
                    "width": item.pop("bbox_width"),
                    "height": item.pop("bbox_height"),
                }
                item["evidence"] = []
                for row in evidence:
                    ev = dict(row)
                    ev["geometry"] = json.loads(ev.pop("geometry_json") or "{}")
                    ev["provenance"] = json.loads(ev.pop("provenance_json") or "{}")
                    item["evidence"].append(ev)
                result.append(item)
        return result
