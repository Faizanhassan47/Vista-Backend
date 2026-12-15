-- Phase 4: Unified imaging assets layer (idempotent).

IF OBJECT_ID('dbo.imaging_assets','U') IS NULL
CREATE TABLE dbo.imaging_assets (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_imaging_assets PRIMARY KEY,
    org_num INT NULL,
    case_id INT NULL REFERENCES dbo.cases(id) ON DELETE SET NULL,
    modality VARCHAR(40) NULL,
    file_format VARCHAR(40) NOT NULL,
    storage_uri VARCHAR(2048) NOT NULL,
    file_size BIGINT NULL,
    checksum VARCHAR(128) NULL,
    status VARCHAR(40) NOT NULL CONSTRAINT DF_imaging_assets_status DEFAULT ('Ready'),
    created_at DATETIME2 NOT NULL CONSTRAINT DF_imaging_assets_created DEFAULT (SYSUTCDATETIME())
);
GO

IF COL_LENGTH('dbo.slides','asset_id') IS NULL
    ALTER TABLE dbo.slides ADD asset_id INT NULL;
IF COL_LENGTH('dbo.dicom_studies','asset_id') IS NULL
    ALTER TABLE dbo.dicom_studies ADD asset_id INT NULL;
GO

IF OBJECT_ID('FK_slides_asset','F') IS NULL AND COL_LENGTH('dbo.slides','asset_id') IS NOT NULL
    AND OBJECT_ID('dbo.imaging_assets','U') IS NOT NULL
    ALTER TABLE dbo.slides ADD CONSTRAINT FK_slides_asset FOREIGN KEY (asset_id) REFERENCES dbo.imaging_assets(id) ON DELETE SET NULL;
IF OBJECT_ID('FK_dicom_studies_asset','F') IS NULL AND COL_LENGTH('dbo.dicom_studies','asset_id') IS NOT NULL
    AND OBJECT_ID('dbo.imaging_assets','U') IS NOT NULL
    ALTER TABLE dbo.dicom_studies ADD CONSTRAINT FK_dicom_studies_asset FOREIGN KEY (asset_id) REFERENCES dbo.imaging_assets(id) ON DELETE SET NULL;
GO

IF COL_LENGTH('dbo.ai_jobs','asset_id') IS NULL
    ALTER TABLE dbo.ai_jobs ADD asset_id INT NULL;
IF OBJECT_ID('FK_ai_jobs_asset','F') IS NULL AND COL_LENGTH('dbo.ai_jobs','asset_id') IS NOT NULL
    AND OBJECT_ID('dbo.imaging_assets','U') IS NOT NULL
    ALTER TABLE dbo.ai_jobs ADD CONSTRAINT FK_ai_jobs_asset FOREIGN KEY (asset_id) REFERENCES dbo.imaging_assets(id) ON DELETE SET NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_imaging_assets_case' AND object_id=OBJECT_ID('dbo.imaging_assets'))
    CREATE INDEX idx_imaging_assets_case ON dbo.imaging_assets(case_id, created_at DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_imaging_assets_org' AND object_id=OBJECT_ID('dbo.imaging_assets'))
    CREATE INDEX idx_imaging_assets_org ON dbo.imaging_assets(org_num) WHERE org_num IS NOT NULL;
GO
