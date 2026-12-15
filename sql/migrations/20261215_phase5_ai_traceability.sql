-- Phase 5: AI traceability — job attempts, result reviews, evidence sources (idempotent).

IF OBJECT_ID('dbo.ai_job_attempts','U') IS NULL
CREATE TABLE dbo.ai_job_attempts (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_job_attempts PRIMARY KEY,
    ai_job_id INT NOT NULL REFERENCES dbo.ai_jobs(id) ON DELETE CASCADE,
    attempt_number INT NOT NULL,
    status VARCHAR(30) NOT NULL,
    error_detail NVARCHAR(MAX) NULL,
    metrics_json NVARCHAR(MAX) NULL,
    started_at DATETIME2 NOT NULL CONSTRAINT DF_ai_job_attempts_started DEFAULT (SYSUTCDATETIME()),
    completed_at DATETIME2 NULL,
    CONSTRAINT UQ_ai_job_attempts UNIQUE (ai_job_id, attempt_number),
    CONSTRAINT CK_ai_job_attempts_metrics CHECK (metrics_json IS NULL OR ISJSON(metrics_json)=1)
);
GO

IF OBJECT_ID('dbo.ai_result_reviews','U') IS NULL
CREATE TABLE dbo.ai_result_reviews (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_result_reviews PRIMARY KEY,
    ai_result_id INT NOT NULL REFERENCES dbo.ai_results(id) ON DELETE CASCADE,
    previous_status VARCHAR(30) NULL,
    new_status VARCHAR(30) NOT NULL,
    reviewed_by VARCHAR(255) NOT NULL,
    review_note NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_result_reviews_created DEFAULT (SYSUTCDATETIME())
);
GO

IF OBJECT_ID('dbo.ai_inference_metrics','U') IS NULL
CREATE TABLE dbo.ai_inference_metrics (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_inference_metrics PRIMARY KEY,
    ai_job_id INT NOT NULL,
    attempt_id INT NULL,
    duration_ms INT NULL,
    peak_ram_mb FLOAT NULL,
    cpu_percent FLOAT NULL,
    gpu_percent FLOAT NULL,
    extra_json NVARCHAR(MAX) NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_inference_metrics_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT CK_ai_inference_metrics_json CHECK (extra_json IS NULL OR ISJSON(extra_json)=1)
);
GO

IF OBJECT_ID('FK_ai_inference_metrics_job','F') IS NULL AND OBJECT_ID('dbo.ai_inference_metrics','U') IS NOT NULL
    ALTER TABLE dbo.ai_inference_metrics ADD CONSTRAINT FK_ai_inference_metrics_job
    FOREIGN KEY (ai_job_id) REFERENCES dbo.ai_jobs(id) ON DELETE NO ACTION;
IF OBJECT_ID('FK_ai_inference_metrics_attempt','F') IS NULL AND OBJECT_ID('dbo.ai_inference_metrics','U') IS NOT NULL
    ALTER TABLE dbo.ai_inference_metrics ADD CONSTRAINT FK_ai_inference_metrics_attempt
    FOREIGN KEY (attempt_id) REFERENCES dbo.ai_job_attempts(id) ON DELETE NO ACTION;
GO

-- Enforceable evidence source link (typed) while retaining source_analysis_id for compatibility
IF OBJECT_ID('dbo.ai_evidence_sources','U') IS NULL
CREATE TABLE dbo.ai_evidence_sources (
    id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_ai_evidence_sources PRIMARY KEY,
    source_kind VARCHAR(30) NOT NULL,
    source_analysis_id INT NOT NULL,
    model_id INT NULL REFERENCES dbo.ai_models(id),
    model_name VARCHAR(255) NOT NULL,
    model_version VARCHAR(120) NOT NULL,
    slide_id INT NULL REFERENCES dbo.slides(id) ON DELETE SET NULL,
    asset_id INT NULL,
    image_version_id INT NULL REFERENCES dbo.image_versions(id) ON DELETE SET NULL,
    created_at DATETIME2 NOT NULL CONSTRAINT DF_ai_evidence_sources_created DEFAULT (SYSUTCDATETIME()),
    CONSTRAINT UQ_ai_evidence_sources UNIQUE (source_kind, source_analysis_id),
    CONSTRAINT CK_ai_evidence_sources_kind CHECK (source_kind IN ('ai_analyses', 'qc_analyses', 'ai_jobs'))
);
GO

IF COL_LENGTH('dbo.ai_evidence_findings','evidence_source_id') IS NULL
    ALTER TABLE dbo.ai_evidence_findings ADD evidence_source_id INT NULL;
GO

IF OBJECT_ID('FK_ai_evidence_findings_source','F') IS NULL
   AND COL_LENGTH('dbo.ai_evidence_findings','evidence_source_id') IS NOT NULL
   AND OBJECT_ID('dbo.ai_evidence_sources','U') IS NOT NULL
    ALTER TABLE dbo.ai_evidence_findings
    ADD CONSTRAINT FK_ai_evidence_findings_source FOREIGN KEY (evidence_source_id) REFERENCES dbo.ai_evidence_sources(id) ON DELETE SET NULL;
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_ai_job_attempts_job' AND object_id=OBJECT_ID('dbo.ai_job_attempts'))
    CREATE INDEX idx_ai_job_attempts_job ON dbo.ai_job_attempts(ai_job_id, attempt_number DESC);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='idx_ai_result_reviews_result' AND object_id=OBJECT_ID('dbo.ai_result_reviews'))
    CREATE INDEX idx_ai_result_reviews_result ON dbo.ai_result_reviews(ai_result_id, id DESC);
GO
