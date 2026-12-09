# API map

Primary mount: FastAPI app in `app/__init__.py` via `app.api.router.create_api_router`.

| Domain | Facade | Implementation modules |
|--------|--------|------------------------|
| Auth | `app/api/v1/auth_routes.py` | `auth_api.py` |
| Users | `app/api/v1/user_routes.py` | user endpoints currently under auth |
| Radiology | `app/api/v1/radiology_routes.py` | `neuromri_api`, `totalsegmentator_api`, `xray_api`, `dip_api` |
| Pathology | `app/api/v1/pathology_routes.py` | `cases_api`, `patient_api`, `ai_api`, `grandqc_api`, annotations |
| Reports | `app/api/v1/report_routes.py` | `reports_api.py` |

Health: `GET /api/status`
