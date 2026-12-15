-- Read-only schema inventory checklist for Vista enterprise audit.
-- Run against a live database; review result sets (no DDL).

SELECT 'tables' AS section, TABLE_NAME
FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_SCHEMA = 'dbo'
  AND TABLE_NAME IN (
    'patients','cases','accessions','specimens','blocks','slides',
    'patient_encounters','patient_tests','patient_clinical_notes','patient_documents',
    'dicom_studies','dicom_series','dicom_instances',
    'radiology_measurements','radiology_segmentations','radiology_findings',
    'imaging_assets',
    'ai_models','ai_jobs','ai_results','ai_analyses','ai_job_attempts','ai_result_reviews',
    'ai_evidence_findings','ai_evidence_sources','ai_fusion_runs','ai_fusion_sources','ai_fusion_groups',
    'reports','report_reviews','report_signatures','report_amendments','report_templates'
  )
ORDER BY TABLE_NAME;

SELECT 'columns' AS section, TABLE_NAME, COLUMN_NAME, DATA_TYPE, IS_NULLABLE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'dbo'
  AND (
    (TABLE_NAME = 'cases' AND COLUMN_NAME IN ('patient_id','org_num','branch_num'))
    OR (TABLE_NAME = 'patients' AND COLUMN_NAME IN ('org_num','organization_id'))
    OR (TABLE_NAME = 'slides' AND COLUMN_NAME IN ('org_num','asset_id'))
    OR (TABLE_NAME = 'reports' AND COLUMN_NAME IN ('org_num','amended_from_id','workflow_status'))
    OR (TABLE_NAME = 'ai_jobs' AND COLUMN_NAME IN ('org_num','asset_id','slide_id','image_version_id'))
    OR (TABLE_NAME = 'dicom_studies' AND COLUMN_NAME IN ('patient_id','case_id','org_num','asset_id','modality'))
    OR (TABLE_NAME = 'dicom_series' AND COLUMN_NAME = 'slide_id')
    OR (TABLE_NAME = 'ai_evidence_findings' AND COLUMN_NAME = 'evidence_source_id')
  )
ORDER BY TABLE_NAME, COLUMN_NAME;

SELECT 'indexes' AS section, i.name AS index_name, OBJECT_NAME(i.object_id) AS table_name
FROM sys.indexes i
WHERE i.object_id IN (
    OBJECT_ID('dbo.patients'), OBJECT_ID('dbo.cases'), OBJECT_ID('dbo.slides'),
    OBJECT_ID('dbo.ai_jobs'), OBJECT_ID('dbo.reports'), OBJECT_ID('dbo.dicom_studies'),
    OBJECT_ID('dbo.dicom_series'), OBJECT_ID('dbo.imaging_assets')
)
AND i.name IS NOT NULL
ORDER BY table_name, index_name;

SELECT 'fks' AS section, fk.name AS fk_name, OBJECT_NAME(fk.parent_object_id) AS child_table,
       OBJECT_NAME(fk.referenced_object_id) AS parent_table, fk.delete_referential_action_desc
FROM sys.foreign_keys fk
WHERE OBJECT_NAME(fk.parent_object_id) IN (
    'accessions','specimens','blocks','slides','cases','dicom_series','reports','ai_jobs'
)
ORDER BY child_table, fk_name;
