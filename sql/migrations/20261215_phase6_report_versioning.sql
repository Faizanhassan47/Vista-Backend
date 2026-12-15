-- Phase 6: Report signatures and amendments (idempotent).

IF OBJECT_ID('dbo.report_signatures','U') IS NULL
CREATE TABLE dbo.report_signatures (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_report_signatures PRIMARY KEY,
    report_id INT NOT NULL REFERENCES dbo.reports(id) ON DELETE CASCADE,
    signer_username VARCHAR(255) NOT NULL,
    signer_display_name NVARCHAR(255) NULL,
    signer_role VARCHAR(80) NULL,
    meaning VARCHAR(80) NOT NULL CONSTRAINT DF_report_signatures_meaning DEFAULT ('Approval'),
    signed_at DATETIME2 NOT NULL CONSTRAINT DF_report_signatures_signed DEFAULT (SYSUTCDATETIME()),
    signature_hash VARCHAR(128) NULL
);
GO

IF OBJECT_ID('dbo.report_amendments','U') IS NULL
CREATE TABLE dbo.report_amendments (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_report_amendments PRIMARY KEY,
    prior_report_id INT NOT NULL REFERENCES dbo.reports(id),
    new_report_id INT NOT NULL REFERENCES dbo.reports(id),
    reason NVARCHAR(2000) NOT NULL,
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_report_amendments_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_report_amendments_new UNIQUE (new_report_id)
);
GO

IF COL_LENGTH('dbo.report_templates','version') IS NULL
    ALTER TABLE dbo.report_templates ADD version INT NOT NULL CONSTRAINT DF_report_templates_version DEFAULT (1);
IF COL_LENGTH('dbo.reports','amended_from_id') IS NULL
    ALTER TABLE dbo.reports ADD amended_from_id INT NULL;
GO

IF OBJECT_ID('FK_reports_amended_from','F') IS NULL AND COL_LENGTH('dbo.reports','amended_from_id') IS NOT NULL
    ALTER TABLE dbo.reports ADD CONSTRAINT FK_reports_amended_from FOREIGN KEY (amended_from_id) REFERENCES dbo.reports(id);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_report_signatures_report' AND object_id=OBJECT_ID('dbo.report_signatures'))
    CREATE INDEX idx_report_signatures_report ON dbo.report_signatures(report_id, signed_at DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_report_amendments_prior' AND object_id=OBJECT_ID('dbo.report_amendments'))
    CREATE INDEX idx_report_amendments_prior ON dbo.report_amendments(prior_report_id, id DESC);
GO
