# Database schema

Schema initialization is driven by:

- `sql/` package (`init_db`)
- per-domain `init_*_schema` helpers wired in `app/api/router.py`

Core tables include users, cases, slides, reports, AI analysis / QC tables, and optional fusion tables (`sql/ai_fusion_migration.sql`).

Connection settings live in `app/core/config.py` and `.env` (`DB_SERVER`, `DB_NAME`, etc.).
