"""Authenticated chest X-ray analysis. Research scores only."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.core.security import AI_READ_ROLES, AI_RUN_ROLES
from app.services.radiology.xray_engine import MODEL_NAME, WEIGHTS, XrayError, predict_path, python_executable, weights_file

logger = logging.getLogger("pathology.xray")


class XrayRequest(BaseModel):
    slide_id: int
    index: int = Field(0, ge=0)


def create_xray_router(
    connect_func,
    require_roles_func,
    get_current_user_func,
    get_slide_func,
    get_case_func,
    stored_path_func,
    require_assigned_case_func,
    audit_func=None,
):
    router = APIRouter(tags=["Chest X-ray"])

    def record(user, action, slide_id, details):
        if not audit_func or not connect_func:
            return
        try:
            from contextlib import closing
            with closing(connect_func()) as db:
                audit_func(db, user.get("username", ""), action, "slide", str(slide_id or ""), details)
        except Exception:
            logger.exception("Chest X-ray audit write failed")

    @router.get("/api/ai/xray/status", dependencies=[Depends(require_roles_func(AI_READ_ROLES))])
    def xray_status():
        return {
            "model_name": MODEL_NAME,
            "weights": WEIGHTS,
            "configured": bool(python_executable() and Path(python_executable()).is_file() and weights_file().is_file()),
            "device": "cpu",
            "research_use_only": True,
        }

    @router.post("/api/ai/xray/predict", dependencies=[Depends(require_roles_func(AI_RUN_ROLES))])
    async def xray_predict(body: XrayRequest, current_user: dict = Depends(get_current_user_func)):
        slide = get_slide_func(body.slide_id)
        case = get_case_func(slide["case_id"])
        require_assigned_case_func(case, current_user)
        if slide["file_type"] not in {"dicom-stack", "raster"}:
            raise HTTPException(400, "Chest X-ray analysis accepts a PNG, JPG, or CR/DX DICOM image")
        try:
            path = await run_in_threadpool(_image_path, slide, body.index, stored_path_func, connect_func)
            result = await run_in_threadpool(predict_path, path)
        except XrayError as exc:
            status = 503 if exc.category in {"not_configured", "missing_weights", "inference_failed"} else 400
            record(current_user, "xray.predict_failed", body.slide_id, f"category={exc.category}")
            raise HTTPException(status, str(exc)) from exc
        record(current_user, "xray.predict", body.slide_id, f"status=completed; seconds={result.get('inference_seconds')}")
        return result

    return router


def _image_path(slide, index, stored_path_func, connect_func):
    import json
    path = Path(stored_path_func(slide["filename"]))
    if slide["file_type"] == "raster":
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            raise XrayError("Chest X-ray analysis accepts a PNG or JPG picture", "invalid_image")
        return path
    metadata = {}
    if connect_func:
        from contextlib import closing
        with closing(connect_func()) as db:
            version = db.execute(
                "SELECT metadata_json FROM image_versions WHERE slide_id = ? ORDER BY version DESC",
                (slide["id"],),
            ).fetchone()
        if version and version.get("metadata_json"):
            metadata = json.loads(version["metadata_json"])
    instances = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
    files = instances or ([path] if path.is_file() else [])
    if not files:
        raise XrayError("The stored DICOM image is missing", "missing_image")
    if index >= len(files):
        raise XrayError("The selected image is outside this series", "invalid_image")
    return files[index]
