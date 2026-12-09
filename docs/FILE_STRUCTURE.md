# Backend file structure

```text
backend/
├── main.py
├── requirements.txt
├── README.md
├── .gitignore
├── app/
│   ├── api/           # router.py + v1 domain routes
│   ├── controllers/   # request/response orchestration
│   ├── services/      # business logic
│   ├── repositories/  # DB access
│   ├── schemas/       # request/response schemas
│   ├── models/        # domain models
│   ├── database/      # connection + session
│   ├── ai/            # radiology + pathology model wrappers
│   ├── processing/    # DICOM / NIfTI / WSI / HU helpers
│   ├── middleware/    # auth, CSRF, errors, rate limits
│   ├── core/          # config, security, exceptions, logger
│   └── utils/
├── storage/
│   ├── uploads/
│   ├── model_weights/
│   ├── results/
│   └── temp/
├── tests/
├── scripts/
└── docs/
```

Existing feature modules (cases, patients, AI jobs, etc.) live under `app/api/v1/*_api.py` and `app/services/`, with domain facades in the named `*_routes.py` / `*_controller.py` / `*_service.py` files.
