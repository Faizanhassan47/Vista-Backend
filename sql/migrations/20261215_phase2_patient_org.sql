-- Phase 2: Direct patient–case link + organization isolation (idempotent).

-- 2a. cases.patient_id
IF COL_LENGTH('dbo.cases','patient_id') IS NULL
    ALTER TABLE dbo.cases ADD patient_id INT NULL;
GO

IF OBJECT_ID('FK_cases_patient','F') IS NULL AND COL_LENGTH('dbo.cases','patient_id') IS NOT NULL
    ALTER TABLE dbo.cases ADD CONSTRAINT FK_cases_patient FOREIGN KEY (patient_id) REFERENCES dbo.patients(id) ON DELETE SET NULL;
GO

-- Backfill from most recent accession with a patient
UPDATE c
SET patient_id = src.patient_id
FROM dbo.cases c
OUTER APPLY (
    SELECT TOP 1 a.patient_id
    FROM dbo.accessions a
    WHERE a.case_id = c.id AND a.patient_id IS NOT NULL
    ORDER BY a.created_at DESC, a.id DESC
) src
WHERE c.patient_id IS NULL AND src.patient_id IS NOT NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_cases_patient_id' AND object_id=OBJECT_ID('dbo.cases'))
    CREATE INDEX idx_cases_patient_id ON dbo.cases(patient_id) WHERE patient_id IS NOT NULL;
GO

-- 2b. Organization columns
IF COL_LENGTH('dbo.patients','org_num') IS NULL
    ALTER TABLE dbo.patients ADD org_num INT NULL;
IF COL_LENGTH('dbo.cases','org_num') IS NULL
    ALTER TABLE dbo.cases ADD org_num INT NULL;
IF COL_LENGTH('dbo.cases','branch_num') IS NULL
    ALTER TABLE dbo.cases ADD branch_num INT NULL;
IF COL_LENGTH('dbo.slides','org_num') IS NULL
    ALTER TABLE dbo.slides ADD org_num INT NULL;
IF COL_LENGTH('dbo.reports','org_num') IS NULL
    ALTER TABLE dbo.reports ADD org_num INT NULL;
IF COL_LENGTH('dbo.ai_jobs','org_num') IS NULL
    ALTER TABLE dbo.ai_jobs ADD org_num INT NULL;
GO

-- Backfill patients.org_num from numeric organization_id when possible
UPDATE p
SET org_num = TRY_CAST(p.organization_id AS INT)
FROM dbo.patients p
WHERE p.org_num IS NULL
  AND p.organization_id IS NOT NULL
  AND TRY_CAST(p.organization_id AS INT) IS NOT NULL
  AND EXISTS (
      SELECT 1 FROM dbo.organization o
      WHERE o.organization_number = TRY_CAST(p.organization_id AS INT)
  );
GO

-- Backfill cases from patient
UPDATE c
SET org_num = p.org_num
FROM dbo.cases c
JOIN dbo.patients p ON p.id = c.patient_id
WHERE c.org_num IS NULL AND p.org_num IS NOT NULL;
GO

-- Backfill slides from cases
UPDATE s
SET org_num = c.org_num
FROM dbo.slides s
JOIN dbo.cases c ON c.id = s.case_id
WHERE s.org_num IS NULL AND c.org_num IS NOT NULL;
GO

-- Backfill reports from cases
UPDATE r
SET org_num = c.org_num
FROM dbo.reports r
JOIN dbo.cases c ON c.id = r.case_id
WHERE r.org_num IS NULL AND c.org_num IS NOT NULL;
GO

-- Backfill ai_jobs from slides
UPDATE j
SET org_num = s.org_num
FROM dbo.ai_jobs j
JOIN dbo.slides s ON s.id = j.slide_id
WHERE j.org_num IS NULL AND s.org_num IS NOT NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_patients_org_identifier' AND object_id=OBJECT_ID('dbo.patients'))
    CREATE INDEX idx_patients_org_identifier ON dbo.patients(org_num, patient_identifier);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_cases_org_created' AND object_id=OBJECT_ID('dbo.cases'))
    CREATE INDEX idx_cases_org_created ON dbo.cases(org_num, created_at DESC, id DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_slides_org_num' AND object_id=OBJECT_ID('dbo.slides'))
    CREATE INDEX idx_slides_org_num ON dbo.slides(org_num) WHERE org_num IS NOT NULL;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_reports_org_num' AND object_id=OBJECT_ID('dbo.reports'))
    CREATE INDEX idx_reports_org_num ON dbo.reports(org_num) WHERE org_num IS NOT NULL;
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_ai_jobs_org_status' AND object_id=OBJECT_ID('dbo.ai_jobs'))
    CREATE INDEX idx_ai_jobs_org_status ON dbo.ai_jobs(org_num, status, created_at DESC);
GO
