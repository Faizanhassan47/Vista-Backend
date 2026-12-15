-- Phase 8: Clinical data protection — archive, retention, orphan monitoring (idempotent).
-- Does not change existing ON DELETE CASCADE rules.

IF COL_LENGTH('dbo.cases','archived_at') IS NULL
    ALTER TABLE dbo.cases ADD archived_at DATETIME2 NULL;
IF COL_LENGTH('dbo.cases','archive_reason') IS NULL
    ALTER TABLE dbo.cases ADD archive_reason NVARCHAR(1000) NULL;
IF COL_LENGTH('dbo.slides','archived_at') IS NULL
    ALTER TABLE dbo.slides ADD archived_at DATETIME2 NULL;
IF COL_LENGTH('dbo.reports','archived_at') IS NULL
    ALTER TABLE dbo.reports ADD archived_at DATETIME2 NULL;
IF COL_LENGTH('dbo.patients','retention_policy') IS NULL
    ALTER TABLE dbo.patients ADD retention_policy VARCHAR(40) NULL;
GO

IF OBJECT_ID('dbo.clinical_deletion_events','U') IS NULL
CREATE TABLE dbo.clinical_deletion_events (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_clinical_deletion_events PRIMARY KEY,
    entity_type VARCHAR(40) NOT NULL,
    entity_id INT NOT NULL,
    org_num INT NULL,
    action VARCHAR(40) NOT NULL,
    reason NVARCHAR(2000) NULL,
    actor_username VARCHAR(255) NOT NULL,
    legal_hold BIT NOT NULL CONSTRAINT DF_clinical_deletion_legal_hold DEFAULT (0),
    details_json NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_clinical_deletion_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_clinical_deletion_details CHECK (details_json IS NULL OR ISJSON(details_json)=1)
);
GO

IF OBJECT_ID('dbo.data_integrity_checks','U') IS NULL
CREATE TABLE dbo.data_integrity_checks (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_data_integrity_checks PRIMARY KEY,
    check_name VARCHAR(120) NOT NULL,
    status VARCHAR(30) NOT NULL,
    finding_count INT NOT NULL CONSTRAINT DF_data_integrity_count DEFAULT (0),
    details_json NVARCHAR(MAX) NULL,
    run_by VARCHAR(255) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_data_integrity_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_data_integrity_details CHECK (details_json IS NULL OR ISJSON(details_json)=1)
);
GO

IF OBJECT_ID('dbo.schema_migration_log','U') IS NULL
CREATE TABLE dbo.schema_migration_log (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_schema_migration_log PRIMARY KEY,
    script_name VARCHAR(255) NOT NULL,
    batch_index INT NOT NULL,
    status VARCHAR(30) NOT NULL,
    error_detail NVARCHAR(2000) NULL,
    applied_at DATETIME2 NOT NULL CONSTRAINT DF_schema_migration_log_applied DEFAULT (SYSUTCDATETIME())
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_clinical_deletion_entity' AND object_id=OBJECT_ID('dbo.clinical_deletion_events'))
    CREATE INDEX idx_clinical_deletion_entity ON dbo.clinical_deletion_events(entity_type, entity_id, created_at DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_cases_archived_at' AND object_id=OBJECT_ID('dbo.cases'))
    CREATE INDEX idx_cases_archived_at ON dbo.cases(archived_at) WHERE archived_at IS NOT NULL;
GO
