-- Phase 3: Independent radiology architecture (idempotent).
-- Keeps dicom_series.slide_id nullable for pathology DICOM-WSI bridge.

IF COL_LENGTH('dbo.dicom_studies','patient_id') IS NULL
    ALTER TABLE dbo.dicom_studies ADD patient_id INT NULL;
IF COL_LENGTH('dbo.dicom_studies','case_id') IS NULL
    ALTER TABLE dbo.dicom_studies ADD case_id INT NULL;
IF COL_LENGTH('dbo.dicom_studies','org_num') IS NULL
    ALTER TABLE dbo.dicom_studies ADD org_num INT NULL;
IF COL_LENGTH('dbo.dicom_studies','modality') IS NULL
    ALTER TABLE dbo.dicom_studies ADD modality VARCHAR(40) NULL;
IF COL_LENGTH('dbo.dicom_studies','study_description') IS NULL
    ALTER TABLE dbo.dicom_studies ADD study_description NVARCHAR(512) NULL;
IF COL_LENGTH('dbo.dicom_studies','study_date') IS NULL
    ALTER TABLE dbo.dicom_studies ADD study_date DATE NULL;
GO

IF OBJECT_ID('FK_dicom_studies_patient','F') IS NULL AND COL_LENGTH('dbo.dicom_studies','patient_id') IS NOT NULL
    ALTER TABLE dbo.dicom_studies ADD CONSTRAINT FK_dicom_studies_patient FOREIGN KEY (patient_id) REFERENCES dbo.patients(id) ON DELETE SET NULL;
IF OBJECT_ID('FK_dicom_studies_case','F') IS NULL AND COL_LENGTH('dbo.dicom_studies','case_id') IS NOT NULL
    ALTER TABLE dbo.dicom_studies ADD CONSTRAINT FK_dicom_studies_case FOREIGN KEY (case_id) REFERENCES dbo.cases(id) ON DELETE SET NULL;
GO

-- Backfill study case/patient from linked series→slide→case
UPDATE st
SET case_id = src.case_id,
    patient_id = COALESCE(st.patient_id, src.patient_id),
    org_num = COALESCE(st.org_num, src.org_num)
FROM dbo.dicom_studies st
OUTER APPLY (
    SELECT TOP 1 s.case_id, c.patient_id, c.org_num
    FROM dbo.dicom_series ds
    JOIN dbo.slides s ON s.id = ds.slide_id
    JOIN dbo.cases c ON c.id = s.case_id
    WHERE ds.study_id = st.id AND ds.slide_id IS NOT NULL
    ORDER BY ds.id
) src
WHERE (st.case_id IS NULL OR st.patient_id IS NULL OR st.org_num IS NULL)
  AND src.case_id IS NOT NULL;
GO

IF OBJECT_ID('dbo.radiology_measurements','U') IS NULL
CREATE TABLE dbo.radiology_measurements (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_radiology_measurements PRIMARY KEY,
    study_id INT NOT NULL REFERENCES dbo.dicom_studies(id) ON DELETE CASCADE,
    series_id INT NULL REFERENCES dbo.dicom_series(id) ON DELETE SET NULL,
    instance_id INT NULL REFERENCES dbo.dicom_instances(id) ON DELETE SET NULL,
    measurement_type VARCHAR(80) NOT NULL,
    label NVARCHAR(255) NULL,
    value_json NVARCHAR(MAX) NOT NULL,
    unit VARCHAR(40) NULL,
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_radiology_measurements_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_radiology_measurements_json CHECK (ISJSON(value_json)=1)
);
GO

IF OBJECT_ID('dbo.radiology_segmentations','U') IS NULL
CREATE TABLE dbo.radiology_segmentations (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_radiology_segmentations PRIMARY KEY,
    study_id INT NOT NULL REFERENCES dbo.dicom_studies(id) ON DELETE CASCADE,
    series_id INT NULL REFERENCES dbo.dicom_series(id) ON DELETE SET NULL,
    label NVARCHAR(255) NOT NULL,
    organ_or_lesion VARCHAR(120) NULL,
    geometry_json NVARCHAR(MAX) NOT NULL,
    storage_uri VARCHAR(1024) NULL,
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_radiology_segmentations_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_radiology_segmentations_json CHECK (ISJSON(geometry_json)=1)
);
GO

IF OBJECT_ID('dbo.radiology_findings','U') IS NULL
CREATE TABLE dbo.radiology_findings (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_radiology_findings PRIMARY KEY,
    study_id INT NOT NULL REFERENCES dbo.dicom_studies(id) ON DELETE CASCADE,
    case_id INT NULL REFERENCES dbo.cases(id) ON DELETE SET NULL,
    finding_code VARCHAR(80) NULL,
    finding_text NVARCHAR(MAX) NOT NULL,
    laterality VARCHAR(40) NULL,
    severity VARCHAR(40) NULL,
    source_type VARCHAR(30) NOT NULL CONSTRAINT DF_radiology_findings_source DEFAULT ('Human'),
    created_by VARCHAR(255) NOT NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_radiology_findings_created DEFAULT (SYSUTCDATETIME())
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_dicom_studies_case' AND object_id=OBJECT_ID('dbo.dicom_studies'))
    CREATE INDEX idx_dicom_studies_case ON dbo.dicom_studies(case_id) WHERE case_id IS NOT NULL;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_dicom_studies_patient' AND object_id=OBJECT_ID('dbo.dicom_studies'))
    CREATE INDEX idx_dicom_studies_patient ON dbo.dicom_studies(patient_id) WHERE patient_id IS NOT NULL;
GO
