"""Smoke: case intelligence router factory imports and mounts cleanly."""

from routes.ai_case_intelligence_api import create_ai_case_intelligence_router


def test_case_intelligence_router_exposes_expected_paths():
    router = create_ai_case_intelligence_router(
        connect_func=lambda: None,
        require_roles_func=lambda _roles: lambda: None,
        get_current_user_func=lambda: {"username": "tester", "role": "Pathologist"},
        get_case_func=lambda _id: {"id": 1, "assigned_to": "tester"},
        require_assigned_case_func=lambda _case, _user: None,
        get_slide_func=lambda _id: {"id": 1, "case_id": 1},
    )
    paths = {getattr(route, "path", None) for route in router.routes}
    assert "/api/cases/{case_pk}/ai/fusion/summary" in paths
    assert "/api/cases/{case_pk}/ai/report-evidence" in paths
    assert "/api/cases/{case_pk}/ai-report-draft" in paths
    assert "/api/ai/fusion/runs/{from_run_id}/compare/{to_run_id}" in paths


def test_api_module_exports_case_intelligence():
    from routes import api as api_module

    assert "create_ai_case_intelligence_router" in api_module.__all__
