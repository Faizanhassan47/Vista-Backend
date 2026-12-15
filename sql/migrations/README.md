# Vista enterprise schema migrations

Idempotent SQL Server scripts applied automatically at startup via `sql.enterprise_schema.apply_enterprise_schema` (called from `init_tables.init_db` and `app.api.router.init_all_schemas`).

| Script | Phase |
|--------|--------|
| `20261215_phase1_schema_reconcile.sql` | Patient domain, DICOM, ai_results, fusion repo tables, indexes |
| `20261215_phase2_patient_org.sql` | `cases.patient_id`, org columns, backfills |
| `20261215_phase3_radiology.sql` | Study patient/case linkage, radiology findings tables |
| `20261215_phase4_imaging_assets.sql` | Unified `imaging_assets` |
| `20261215_phase5_ai_traceability.sql` | Job attempts, result reviews, evidence sources |
| `20261215_phase6_report_versioning.sql` | Signatures, amendments |
| `20261215_phase8_clinical_protection.sql` | Archive columns, deletion events, integrity/migration logs |
| `schema_inventory.sql` | Read-only audit checklist (manual) |

Do **not** change `ON DELETE CASCADE` rules here without tested retention workflows.

Validation: `python scripts/validate_enterprise_db.py`  
Admin APIs: `GET /api/platform/integrity/validate`, `GET /api/platform/migrations/status`, `POST /api/platform/cases/{id}/archive`
