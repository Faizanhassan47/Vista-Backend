"""Radiology domain routes aggregator."""

from fastapi import APIRouter
from app.api.v1.neuromri_api import create_neuromri_router
from app.api.v1.totalsegmentator_api import create_totalsegmentator_router
from app.api.v1.xray_api import create_xray_router
from app.api.v1.dip_api import create_dip_router


def include_radiology_routes(master, **kwargs):
    master.include_router(create_neuromri_router(**{k: kwargs[k] for k in (
        "connect_func", "require_roles_func", "get_current_user_func",
        "get_slide_func", "get_case_func", "stored_path_func",
        "require_assigned_case_func", "audit_func",
    ) if k in kwargs}))
    master.include_router(create_totalsegmentator_router(**{k: kwargs[k] for k in (
        "connect_func", "require_roles_func", "get_current_user_func",
        "get_slide_func", "get_case_func", "stored_path_func",
        "require_assigned_case_func", "audit_func",
    ) if k in kwargs}))
    master.include_router(create_xray_router(**{k: kwargs[k] for k in (
        "connect_func", "require_roles_func", "get_current_user_func",
        "get_slide_func", "get_case_func", "stored_path_func",
        "require_assigned_case_func", "audit_func",
    ) if k in kwargs}))
    master.include_router(create_dip_router(**{k: kwargs[k] for k in (
        "connect_func", "require_roles_func", "get_slide_func",
        "get_case_func", "stored_path_func", "require_assigned_case_func",
    ) if k in kwargs}))
    return master
