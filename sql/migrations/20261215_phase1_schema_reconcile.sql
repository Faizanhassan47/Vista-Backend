-- Phase 1: Schema reconciliation — fold runtime DDL into canonical shapes (idempotent).
-- Does not change ON DELETE CASCADE rules.

-- Patient domain (from patient_api runtime DDL)
IF OBJECT_ID('dbo.patient_identity_mappings','U') IS NULL
CREATE TABLE dbo.patient_identity_mappings (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_identity_mappings PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    authority VARCHAR(120) NOT NULL,
    identifier_value VARCHAR(255) NOT NULL,
    identifier_type VARCHAR(80) NOT NULL CONSTRAINT DF_patient_identity_type DEFAULT ('External'),
    is_primary BIT NOT NULL CONSTRAINT DF_patient_identity_primary DEFAULT (0),
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_identity_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_patient_identity_mapping UNIQUE (authority, identifier_value)
);
GO

IF OBJECT_ID('dbo.patient_medical_history','U') IS NULL
CREATE TABLE dbo.patient_medical_history (
    patient_id INT NOT NULL CONSTRAINT PK_patient_medical_history PRIMARY KEY REFERENCES dbo.patients(id),
    schema_version VARCHAR(20) NOT NULL CONSTRAINT DF_patient_mh_schema DEFAULT ('1.0'),
    history_json NVARCHAR(MAX) NOT NULL CONSTRAINT DF_patient_mh_json DEFAULT ('{}'),
    revision_number INT NOT NULL CONSTRAINT DF_patient_mh_rev DEFAULT (1),
    created_by VARCHAR(255) NOT NULL,
    updated_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_mh_created DEFAULT (SYSUTCDATETIME()),
    updated_at DATETIME2 NOT NULL CONSTRAINT DF_patient_mh_updated DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_patient_medical_history_json CHECK (ISJSON(history_json)=1)
);
GO

IF OBJECT_ID('dbo.patient_medical_history_revisions','U') IS NULL
CREATE TABLE dbo.patient_medical_history_revisions (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_mh_revisions PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    revision_number INT NOT NULL,
    schema_version VARCHAR(20) NOT NULL,
    history_json NVARCHAR(MAX) NOT NULL,
    changed_by VARCHAR(255) NOT NULL,
    change_reason NVARCHAR(1000) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_mh_rev_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_patient_history_revision UNIQUE (patient_id, revision_number),
    CONSTRAINT CK_patient_history_revision_json CHECK (ISJSON(history_json)=1)
);
GO

IF OBJECT_ID('dbo.patient_encounters','U') IS NULL
CREATE TABLE dbo.patient_encounters (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_encounters PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    encounter_identifier VARCHAR(120) NOT NULL,
    encounter_type VARCHAR(80) NOT NULL,
    status VARCHAR(30) NOT NULL CONSTRAINT DF_patient_encounter_status DEFAULT ('Open'),
    occurred_at DATETIME2 NOT NULL,
    ended_at DATETIME2 NULL,
    location NVARCHAR(255) NULL,
    clinician VARCHAR(255) NULL,
    metadata_json NVARCHAR(MAX) NULL,
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_encounter_created DEFAULT (SYSUTCDATETIME()),
    updated_at DATETIME2 NOT NULL CONSTRAINT DF_patient_encounter_updated DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_patient_encounter UNIQUE (patient_id, encounter_identifier),
    CONSTRAINT CK_patient_encounter_json CHECK (metadata_json IS NULL OR ISJSON(metadata_json)=1)
);
GO

IF OBJECT_ID('dbo.patient_tests','U') IS NULL
CREATE TABLE dbo.patient_tests (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_tests PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    encounter_id INT NULL REFERENCES dbo.patient_encounters(id),
    case_id INT NULL REFERENCES dbo.cases(id),
    report_id INT NULL REFERENCES dbo.reports(id),
    test_identifier VARCHAR(120) NOT NULL,
    test_name NVARCHAR(255) NOT NULL,
    test_category VARCHAR(100) NOT NULL,
    order_date DATETIME2 NULL,
    collection_date DATETIME2 NULL,
    result_date DATETIME2 NULL,
    status VARCHAR(30) NOT NULL CONSTRAINT DF_patient_tests_status DEFAULT ('Ordered'),
    summary_result NVARCHAR(2000) NULL,
    source_system VARCHAR(120) NOT NULL CONSTRAINT DF_patient_tests_source DEFAULT ('Digital Pathology'),
    provenance_json NVARCHAR(MAX) NULL,
    created_by VARCHAR(255) NOT NULL,
    updated_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_tests_created DEFAULT (SYSUTCDATETIME()),
    updated_at DATETIME2 NOT NULL CONSTRAINT DF_patient_tests_updated DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_patient_test_identifier UNIQUE (patient_id, test_identifier),
    CONSTRAINT CK_patient_test_provenance_json CHECK (provenance_json IS NULL OR ISJSON(provenance_json)=1)
);
GO

IF OBJECT_ID('dbo.patient_test_results','U') IS NULL
CREATE TABLE dbo.patient_test_results (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_test_results PRIMARY KEY,
    test_id INT NOT NULL REFERENCES dbo.patient_tests(id),
    analyte_name NVARCHAR(255) NOT NULL,
    result_value NVARCHAR(1000) NULL,
    result_type VARCHAR(40) NOT NULL CONSTRAINT DF_patient_test_result_type DEFAULT ('Text'),
    unit NVARCHAR(80) NULL,
    reference_range NVARCHAR(255) NULL,
    abnormal_flag VARCHAR(30) NULL,
    result_json NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_test_results_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_patient_test_result_json CHECK (result_json IS NULL OR ISJSON(result_json)=1)
);
GO

IF OBJECT_ID('dbo.patient_clinical_notes','U') IS NULL
CREATE TABLE dbo.patient_clinical_notes (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_clinical_notes PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    case_id INT NULL REFERENCES dbo.cases(id),
    encounter_id INT NULL REFERENCES dbo.patient_encounters(id),
    note_type VARCHAR(80) NOT NULL CONSTRAINT DF_patient_notes_type DEFAULT ('Clinical'),
    note_text NVARCHAR(MAX) NOT NULL,
    revision_number INT NOT NULL CONSTRAINT DF_patient_notes_rev DEFAULT (1),
    is_archived BIT NOT NULL CONSTRAINT DF_patient_notes_archived DEFAULT (0),
    created_by VARCHAR(255) NOT NULL,
    updated_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_notes_created DEFAULT (SYSUTCDATETIME()),
    updated_at DATETIME2 NOT NULL CONSTRAINT DF_patient_notes_updated DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.patient_clinical_note_revisions','U') IS NULL
CREATE TABLE dbo.patient_clinical_note_revisions (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_note_revisions PRIMARY KEY,
    note_id INT NOT NULL REFERENCES dbo.patient_clinical_notes(id),
    revision_number INT NOT NULL,
    note_text NVARCHAR(MAX) NOT NULL,
    changed_by VARCHAR(255) NOT NULL,
    change_reason NVARCHAR(1000) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_note_rev_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_patient_note_revision UNIQUE (note_id, revision_number)
);
GO

IF OBJECT_ID('dbo.patient_documents','U') IS NULL
CREATE TABLE dbo.patient_documents (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_documents PRIMARY KEY,
    patient_id INT NOT NULL REFERENCES dbo.patients(id),
    case_id INT NULL REFERENCES dbo.cases(id),
    document_type VARCHAR(80) NOT NULL,
    original_filename NVARCHAR(512) NOT NULL,
    stored_filename VARCHAR(512) NOT NULL CONSTRAINT UQ_patient_documents_stored UNIQUE,
    content_type VARCHAR(120) NOT NULL,
    file_size BIGINT NOT NULL,
    checksum_sha256 VARCHAR(64) NOT NULL,
    description NVARCHAR(1000) NULL,
    uploaded_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_documents_created DEFAULT (SYSUTCDATETIME()),
    archived_at DATETIME2 NULL,
    scan_status VARCHAR(50) NOT NULL CONSTRAINT DF_patient_doc_scan DEFAULT ('Clean'),
    quarantine_reason NVARCHAR(1000) NULL,
    approved_by VARCHAR(255) NULL,
    approved_at DATETIME2 NULL
);
GO

IF OBJECT_ID('dbo.patient_imports','U') IS NULL
CREATE TABLE dbo.patient_imports (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_patient_imports PRIMARY KEY,
    patient_id INT NULL REFERENCES dbo.patients(id),
    schema_version VARCHAR(20) NOT NULL,
    source_identifier VARCHAR(255) NULL,
    payload_hash VARCHAR(64) NOT NULL,
    status VARCHAR(30) NOT NULL,
    summary_json NVARCHAR(MAX) NOT NULL,
    imported_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_patient_imports_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_patient_import_summary_json CHECK (ISJSON(summary_json)=1)
);
GO

-- DICOM (from init_tables.py)
IF OBJECT_ID('dbo.dicom_studies','U') IS NULL
CREATE TABLE dbo.dicom_studies (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_dicom_studies PRIMARY KEY,
    study_instance_uid VARCHAR(128) NOT NULL CONSTRAINT UQ_dicom_studies_uid UNIQUE,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_dicom_studies_created DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.dicom_series','U') IS NULL
CREATE TABLE dbo.dicom_series (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_dicom_series PRIMARY KEY,
    study_id INT NOT NULL REFERENCES dbo.dicom_studies(id),
    series_instance_uid VARCHAR(128) NOT NULL CONSTRAINT UQ_dicom_series_uid UNIQUE,
    slide_id INT NULL REFERENCES dbo.slides(id),
    sop_class_uid VARCHAR(128) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_dicom_series_created DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.dicom_instances','U') IS NULL
CREATE TABLE dbo.dicom_instances (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_dicom_instances PRIMARY KEY,
    series_id INT NOT NULL REFERENCES dbo.dicom_series(id),
    sop_instance_uid VARCHAR(128) NOT NULL CONSTRAINT UQ_dicom_instances_uid UNIQUE,
    transfer_syntax_uid VARCHAR(128) NULL,
    stored_filename VARCHAR(512) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_dicom_instances_created DEFAULT (SYSUTCDATETIME())
);
GO

-- AI results (from platform_api runtime DDL)
IF OBJECT_ID('dbo.ai_results','U') IS NULL
CREATE TABLE dbo.ai_results (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_results PRIMARY KEY,
    ai_job_id INT NOT NULL REFERENCES dbo.ai_jobs(id),
    result_type VARCHAR(80) NOT NULL,
    geometry_json NVARCHAR(MAX) NULL,
    measurements_json NVARCHAR(MAX) NULL,
    confidence FLOAT NULL,
    raw_output_json NVARCHAR(MAX) NULL,
    review_status VARCHAR(30) NOT NULL CONSTRAINT DF_ai_results_review DEFAULT ('Unreviewed'),
    reviewed_by VARCHAR(255) NULL,
    review_note NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_results_created DEFAULT (SYSUTCDATETIME()),
    reviewed_at DATETIME2 NULL
);
GO

-- Fusion repository tables (coexist with ai_fusion_groups used by case intelligence)
IF COL_LENGTH('dbo.ai_fusion_runs','coordinate_system') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD coordinate_system VARCHAR(40) NULL;
IF COL_LENGTH('dbo.ai_fusion_runs','mpp_x') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD mpp_x FLOAT NULL;
IF COL_LENGTH('dbo.ai_fusion_runs','mpp_y') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD mpp_y FLOAT NULL;
IF COL_LENGTH('dbo.ai_fusion_runs','image_version') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD image_version VARCHAR(120) NULL;
IF COL_LENGTH('dbo.ai_fusion_runs','missing_models_json') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD missing_models_json NVARCHAR(MAX) NULL;
IF COL_LENGTH('dbo.ai_fusion_runs','disclaimer') IS NULL
    ALTER TABLE dbo.ai_fusion_runs ADD disclaimer NVARCHAR(500) NULL;
GO

IF OBJECT_ID('dbo.ai_fusion_sources','U') IS NULL
CREATE TABLE dbo.ai_fusion_sources (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_fusion_sources PRIMARY KEY,
    fusion_id INT NOT NULL REFERENCES dbo.ai_fusion_runs(id) ON DELETE CASCADE,
    feature_code VARCHAR(80) NOT NULL,
    source_table VARCHAR(80) NOT NULL,
    source_analysis_id INT NULL,
    model_name VARCHAR(255) NULL,
    model_version VARCHAR(120) NULL,
    finding_count INT NOT NULL CONSTRAINT DF_ai_fusion_sources_count DEFAULT (0),
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_fusion_sources_created DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.ai_fusion_regions','U') IS NULL
CREATE TABLE dbo.ai_fusion_regions (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_fusion_regions PRIMARY KEY,
    fusion_id INT NOT NULL REFERENCES dbo.ai_fusion_runs(id) ON DELETE CASCADE,
    region_key VARCHAR(120) NOT NULL,
    priority_rank INT NOT NULL CONSTRAINT DF_ai_fusion_regions_rank DEFAULT (0),
    bbox_x INT NOT NULL CONSTRAINT DF_ai_fusion_regions_x DEFAULT (0),
    bbox_y INT NOT NULL CONSTRAINT DF_ai_fusion_regions_y DEFAULT (0),
    bbox_width INT NOT NULL CONSTRAINT DF_ai_fusion_regions_w DEFAULT (0),
    bbox_height INT NOT NULL CONSTRAINT DF_ai_fusion_regions_h DEFAULT (0),
    supporting_sources_json NVARCHAR(MAX) NULL,
    disagreement_json NVARCHAR(MAX) NULL,
    notes_json NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_fusion_regions_created DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.ai_fusion_region_evidence','U') IS NULL
CREATE TABLE dbo.ai_fusion_region_evidence (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_fusion_region_evidence PRIMARY KEY,
    region_id INT NOT NULL REFERENCES dbo.ai_fusion_regions(id) ON DELETE CASCADE,
    feature_code VARCHAR(80) NULL,
    source_analysis_id INT NULL,
    finding_kind VARCHAR(80) NULL,
    label NVARCHAR(255) NULL,
    confidence FLOAT NULL,
    geometry_json NVARCHAR(MAX) NULL,
    provenance_json NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_fusion_region_ev_created DEFAULT (SYSUTCDATETIME())
);
GO

-- Phase 1 indexes
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_patient_encounters_timeline' AND object_id=OBJECT_ID('dbo.patient_encounters'))
    CREATE INDEX idx_patient_encounters_timeline ON dbo.patient_encounters(patient_id, occurred_at DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_patient_tests_history' AND object_id=OBJECT_ID('dbo.patient_tests'))
    CREATE INDEX idx_patient_tests_history ON dbo.patient_tests(patient_id, order_date DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_ai_jobs_slide_id' AND object_id=OBJECT_ID('dbo.ai_jobs'))
    CREATE INDEX idx_ai_jobs_slide_id ON dbo.ai_jobs(slide_id, created_at DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_reports_case_workflow' AND object_id=OBJECT_ID('dbo.reports'))
    CREATE INDEX idx_reports_case_workflow ON dbo.reports(case_id, workflow_status, version DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_dicom_series_slide_id' AND object_id=OBJECT_ID('dbo.dicom_series'))
    CREATE INDEX idx_dicom_series_slide_id ON dbo.dicom_series(slide_id) WHERE slide_id IS NOT NULL;
-- Avoid indexing TEXT/NVARCHAR(MAX) status columns; use created_at only.
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_cases_created_at' AND object_id=OBJECT_ID('dbo.cases'))
    CREATE INDEX idx_cases_created_at ON dbo.cases(created_at DESC, id DESC);
GO
