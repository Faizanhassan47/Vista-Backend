"""
VISTA backend application package.

Run with:
    uvicorn main:app --reload
or:
    uvicorn app:app --reload
"""

import asyncio
from contextlib import asynccontextmanager, closing
import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import APP_NAME, UPLOADS_DIR, WSI_MAX_BYTES, env_bool
from app.database.connection import connect
from app.core.security import audit, get_current_user, require_roles
from app.api import create_api_router, init_all_schemas
from app.middleware import (
    AuthAccessMiddleware,
    CSRFMiddleware,
    ObservabilityMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.middleware.error_middleware import register_error_handlers
from app.processing.wsi_processor import OPENSLIDE_IMPORT_ERROR, openslide, slide_cache
from sql import init_db as init_database_tables


def init_db():
    init_database_tables(connect)


init_db()


@asynccontextmanager
async def lifespan(_app):
    from app.api.v1.platform_api import watched_folder_loop
    from app.services.ai.ai_engine import hovernet_manager
    from app.services.ai.kongnet_engine import kongnet_manager
    from app.services.platform.job_queue import init_job_queue_schema
    from app.workers.job_queue_worker import job_queue_loop

    stop_event = asyncio.Event()
    try:
        init_job_queue_schema(connect)
    except Exception:
        logging.getLogger("pathology.api").exception("background_jobs schema init failed")
    try:
        from app.services.radiology.totalsegmentator_jobs import recover_stale_jobs
        recovered = recover_stale_jobs()
        if recovered:
            logging.getLogger("pathology.api").warning(
                "Recovered %s interrupted TotalSegmentator job(s)", recovered
            )
    except Exception:
        logging.getLogger("pathology.api").exception("TotalSegmentator stale-job recovery failed")

    watcher = asyncio.create_task(watched_folder_loop(connect, stop_event))
    queue_worker = asyncio.create_task(job_queue_loop(connect, stop_event))
    try:
        yield
    finally:
        stop_event.set()
        await watcher
        await queue_worker
        slide_cache.clear()
        hovernet_manager.stop_worker()
        kongnet_manager.stop_worker()


app = FastAPI(title=APP_NAME, lifespan=lifespan)
register_error_handlers(app)

app.add_middleware(ObservabilityMiddleware)
app.add_middleware(AuthAccessMiddleware)
app.add_middleware(CSRFMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()],
    allow_credentials=env_bool("CORS_ALLOW_CREDENTIALS", False),
    allow_methods=[
        method.strip()
        for method in os.getenv("CORS_METHODS", os.getenv("CORS_ALLOW_METHODS", "GET,POST,PATCH,DELETE,OPTIONS")).split(",")
        if method.strip()
    ],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition", "X-Matching-Pixels", "X-Eligible-Pixels", "X-Percentage",
        "X-Width", "X-Height", "X-Unit", "X-Value-Min", "X-Value-Max", "X-Dtype",
        "X-Intensity-Unit", "X-Dim-I", "X-Dim-J", "X-Dim-K", "X-Spacing-I", "X-Spacing-J",
        "X-Spacing-K", "X-Preview", "X-Order", "X-Quality",
    ],
)


def stored_path(filename: str) -> Path:
    if not filename or ".." in Path(filename).parts:
        raise HTTPException(400, "Invalid stored filename")
    path = (UPLOADS_DIR / filename).resolve()
    root = UPLOADS_DIR.resolve()
    if path == root or root not in path.parents:
        raise HTTPException(400, "Invalid stored filename")
    return path


def get_case(case_pk: int):
    with closing(connect()) as db:
        row = db.execute("SELECT * FROM cases WHERE id = ?", (case_pk,)).fetchone()
    if row is None:
        raise HTTPException(404, "Case not found")
    return row


def get_slide(slide_id: int):
    with closing(connect()) as db:
        row = db.execute("SELECT * FROM slides WHERE id = ?", (slide_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Slide not found")
    return row


def require_assigned_case(case, current_user: dict):
    from app.core.org_scope import assert_row_org_access

    # Organization isolation applies to every role except Super Admin.
    assert_row_org_access(case, current_user, "case")
    if current_user["role"] != "Pathologist":
        return
    assigned = (case["reviewer"] or "").strip().casefold()
    identities = {
        (current_user.get("username") or "").strip().casefold(),
        (current_user.get("display_name") or "").strip().casefold(),
    }
    if not assigned or assigned not in identities:
        raise HTTPException(status_code=403, detail="Pathologists may access only cases assigned to them")


def require_slide_access(slide, current_user: dict):
    """Enforce org (+ pathologist assignment) for slide-scoped clinical access."""
    case = get_case(slide["case_id"])
    require_assigned_case(case, current_user)
    return case


@app.get("/api/status")
def api_status():
    return {
        "ok": True,
        "openslide_available": openslide is not None,
        "openslide_error": OPENSLIDE_IMPORT_ERROR,
        "wsi_max_upload_mb": WSI_MAX_BYTES // (1024 * 1024),
    }


init_all_schemas(connect)
app.include_router(
    create_api_router(
        connect_fn=connect,
        require_roles_fn=require_roles,
        get_current_user_fn=get_current_user,
        audit_fn=audit,
        uploads_path=UPLOADS_DIR,
        openslide_module=openslide,
        get_slide_fn=get_slide,
        get_case_fn=get_case,
        require_assigned_case_fn=require_assigned_case,
        stored_path_fn=stored_path,
    )
)
