"""Org-scoped surgical pathology report templates (JSON layout + branding)."""

from __future__ import annotations

from contextlib import closing
import json
from typing import Any


DEFAULT_TEMPLATE_JSON: dict[str, Any] = {
    "title": "Surgical Pathology Report",
    "subtitle": "Precision Pathology | Digital Intelligence | Better Care",
    "logo": None,
    "logo_position": "left",
    "logo_size": 28,
    "omit_empty_sections": True,
    "page": {
        "size": "A4",
        "margin_mm": {"top": 12, "right": 12, "bottom": 16, "left": 12},
        "background_color": "#FFFFFF",
    },
    "fonts": {
        "title": {"family": "helvetica", "size": 16, "weight": "bold", "color": "#133C68"},
        "heading": {"family": "helvetica", "size": 10.5, "weight": "bold", "color": "#133C68"},
        "body": {"family": "helvetica", "size": 9.5, "weight": "normal", "color": "#304458"},
        "label": {"family": "helvetica", "size": 8.5, "weight": "normal", "color": "#64748B"},
        "footer": {"family": "helvetica", "size": 7.5, "weight": "italic", "color": "#4B5F73"},
    },
    "colors": {
        "heading": "#133C68",
        "heading_fill": "#E4EFF8",
        "heading_fill_emphasis": "#2F6FA2",
        "accent": "#CA3D33",
        "border": "#9FBFDA",
        "text": "#304458",
    },
    "sections": {
        "specimen_clinical": "Clinical history / specimen submitted",
        "gross_description": "Gross description",
        "microscopic_findings": "Microscopic description",
        "diagnosis": "Final diagnosis",
        "comments": "Special studies, IHC, comments and recommendations",
    },
    "layout": [
        {"id": "header", "type": "header", "enabled": True, "order": 1},
        {"id": "patient_block", "type": "patient_info", "enabled": True, "order": 2, "heading": "Patient / Case Information"},
        {"id": "specimen_clinical", "type": "section", "enabled": True, "order": 3, "field": "specimen_clinical"},
        {"id": "slides", "type": "slides_list", "enabled": True, "order": 4, "heading": "Digital Slides Reviewed"},
        {"id": "gross_description", "type": "section", "enabled": True, "order": 5, "field": "gross_description"},
        {"id": "microscopic_findings", "type": "section", "enabled": True, "order": 6, "field": "microscopic_findings"},
        {"id": "diagnosis", "type": "section", "enabled": True, "order": 7, "field": "diagnosis", "highlight": True},
        {"id": "comments", "type": "section", "enabled": True, "order": 8, "field": "comments"},
        {"id": "findings", "type": "findings", "enabled": True, "order": 9, "heading": "Linked Findings and Supporting Annotations"},
        {"id": "signoff", "type": "signoff", "enabled": True, "order": 10},
        {"id": "footer", "type": "footer", "enabled": True, "order": 11,
         "text": "Confidential Medical Record - Intended for authorized clinical use only."},
    ],
}


ALLOWED_LOGO_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
    "data:image/jpg;base64,",
    "data:image/svg+xml;base64,",
)


def default_template_json() -> dict[str, Any]:
    return json.loads(json.dumps(DEFAULT_TEMPLATE_JSON))


def parse_template_json(value: Any) -> dict[str, Any]:
    base = default_template_json()
    if value in (None, ""):
        return base
    if isinstance(value, dict):
        raw = value
    else:
        try:
            raw = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return base
        if not isinstance(raw, dict):
            return base
    merged = {**base, **raw}
    if isinstance(raw.get("fonts"), dict):
        fonts = dict(base["fonts"])
        for key, item in raw["fonts"].items():
            if isinstance(item, dict):
                fonts[key] = {**base["fonts"].get(key, {}), **item}
        merged["fonts"] = fonts
    if isinstance(raw.get("colors"), dict):
        merged["colors"] = {**base["colors"], **raw["colors"]}
    if isinstance(raw.get("sections"), dict):
        merged["sections"] = {**base["sections"], **raw["sections"]}
    if isinstance(raw.get("page"), dict):
        merged["page"] = {**base["page"], **raw["page"]}
        if isinstance(raw["page"].get("margin_mm"), dict):
            merged["page"]["margin_mm"] = {**base["page"]["margin_mm"], **raw["page"]["margin_mm"]}
    if isinstance(raw.get("layout"), list) and raw["layout"]:
        merged["layout"] = raw["layout"]
    return merged


def validate_logo(logo: str | None) -> str | None:
    if logo in (None, ""):
        return None
    text = str(logo).strip()
    if not text.startswith(ALLOWED_LOGO_PREFIXES):
        raise ValueError("Logo must be a PNG, JPEG, or SVG data URL")
    # Keep payloads bounded for SQL Server NVARCHAR(MAX) practicality in API requests.
    if len(text) > 1_500_000:
        raise ValueError("Logo is too large (max ~1MB encoded)")
    return text


def normalize_template_payload(body: dict[str, Any]) -> dict[str, Any]:
    template = parse_template_json(body.get("template_json") or body)
    if "title" in body and body["title"]:
        template["title"] = str(body["title"]).strip()[:255]
    if "subtitle" in body:
        template["subtitle"] = str(body.get("subtitle") or "").strip()[:255]
    if "logo" in body or "logo" in template:
        template["logo"] = validate_logo(body.get("logo", template.get("logo")))
    if body.get("logo_position") in {"left", "center", "right"}:
        template["logo_position"] = body["logo_position"]
    if "logo_size" in body or "logo_size" in template:
        try:
            logo_size = float(body.get("logo_size", template.get("logo_size") or 28))
        except (TypeError, ValueError):
            logo_size = 28.0
        template["logo_size"] = max(12.0, min(64.0, logo_size))
    if isinstance(body.get("fonts"), dict):
        defaults = default_template_json()["fonts"]
        fonts = parse_template_json({"fonts": body["fonts"]})["fonts"]
        for key, item in fonts.items():
            if not isinstance(item, dict):
                continue
            fallback = float((defaults.get(key) or {}).get("size") or 10)
            try:
                item["size"] = max(6.0, min(36.0, float(item.get("size") or fallback)))
            except (TypeError, ValueError):
                item["size"] = fallback
        template["fonts"] = fonts
    if isinstance(body.get("colors"), dict):
        template["colors"] = {**template["colors"], **body["colors"]}
    if isinstance(body.get("sections"), dict):
        template["sections"] = {**template["sections"], **{k: str(v)[:255] for k, v in body["sections"].items()}}
    if isinstance(body.get("layout"), list) and body["layout"]:
        template["layout"] = body["layout"]
    return template


def ensure_report_templates_schema(connect_func) -> None:
    """Create / migrate report_templates for org-scoped JSON templates."""
    statements = [
        """
        IF OBJECT_ID('report_templates','U') IS NULL
        CREATE TABLE report_templates (
            id INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
            template_name NVARCHAR(255) NOT NULL,
            org_id INT NULL,
            branch_id INT NULL,
            created_by_user_id INT NULL,
            created_by VARCHAR(255) NOT NULL CONSTRAINT DF_report_templates_created_by DEFAULT (''),
            created_at DATETIME2 NOT NULL CONSTRAINT DF_report_templates_created_at DEFAULT SYSUTCDATETIME(),
            updated_by VARCHAR(255) NULL,
            updated_at DATETIME2 NULL,
            active BIT NOT NULL CONSTRAINT DF_report_templates_active DEFAULT 1,
            is_default BIT NOT NULL CONSTRAINT DF_report_templates_is_default DEFAULT 0,
            name NVARCHAR(255) NULL,
            sections_json NVARCHAR(MAX) NULL,
            template_json NVARCHAR(MAX) NULL
        )
        """,
        "IF COL_LENGTH('report_templates','template_name') IS NULL ALTER TABLE report_templates ADD template_name NVARCHAR(255) NULL",
        "IF COL_LENGTH('report_templates','org_id') IS NULL ALTER TABLE report_templates ADD org_id INT NULL",
        "IF COL_LENGTH('report_templates','branch_id') IS NULL ALTER TABLE report_templates ADD branch_id INT NULL",
        "IF COL_LENGTH('report_templates','created_by_user_id') IS NULL ALTER TABLE report_templates ADD created_by_user_id INT NULL",
        "IF COL_LENGTH('report_templates','updated_by') IS NULL ALTER TABLE report_templates ADD updated_by VARCHAR(255) NULL",
        "IF COL_LENGTH('report_templates','updated_at') IS NULL ALTER TABLE report_templates ADD updated_at DATETIME2 NULL",
        "IF COL_LENGTH('report_templates','template_json') IS NULL ALTER TABLE report_templates ADD template_json NVARCHAR(MAX) NULL",
        "IF COL_LENGTH('report_templates','is_default') IS NULL ALTER TABLE report_templates ADD is_default BIT NOT NULL CONSTRAINT DF_report_templates_is_default DEFAULT 0",
        """
        UPDATE report_templates
        SET template_name = COALESCE(NULLIF(template_name, ''), NULLIF(name, ''), 'Surgical Pathology Report')
        WHERE template_name IS NULL OR template_name = ''
        """,
        """
        UPDATE report_templates
        SET template_json = ?
        WHERE template_json IS NULL OR LTRIM(RTRIM(template_json)) = ''
        """,
    ]
    with closing(connect_func()) as db:
        for index, sql in enumerate(statements):
            if "SET template_json = ?" in sql:
                db.execute(sql, (json.dumps(DEFAULT_TEMPLATE_JSON, separators=(",", ":")),))
            else:
                db.execute(sql)
        # Best-effort FKs (skip if org tables missing in a given environment).
        for ddl in (
            """
            IF OBJECT_ID('FK_report_templates_org','F') IS NULL
               AND OBJECT_ID('organization','U') IS NOT NULL
               AND COL_LENGTH('report_templates','org_id') IS NOT NULL
            ALTER TABLE report_templates
            ADD CONSTRAINT FK_report_templates_org
            FOREIGN KEY (org_id) REFERENCES organization(organization_number)
            """,
            """
            IF OBJECT_ID('FK_report_templates_branch','F') IS NULL
               AND OBJECT_ID('organization_branches','U') IS NOT NULL
               AND COL_LENGTH('report_templates','branch_id') IS NOT NULL
            ALTER TABLE report_templates
            ADD CONSTRAINT FK_report_templates_branch
            FOREIGN KEY (branch_id) REFERENCES organization_branches(branch_number)
            """,
            """
            IF OBJECT_ID('FK_report_templates_created_by','F') IS NULL
               AND OBJECT_ID('users','U') IS NOT NULL
               AND COL_LENGTH('report_templates','created_by_user_id') IS NOT NULL
            ALTER TABLE report_templates
            ADD CONSTRAINT FK_report_templates_created_by
            FOREIGN KEY (created_by_user_id) REFERENCES users(id)
            """,
        ):
            try:
                db.execute(ddl)
            except Exception:
                pass
        existing = db.execute("SELECT TOP 1 id FROM report_templates").fetchone()
        if not existing:
            default_json = json.dumps(DEFAULT_TEMPLATE_JSON, separators=(",", ":"))
            db.execute(
                """
                INSERT INTO report_templates
                  (template_name, name, org_id, branch_id, created_by, active, is_default, sections_json, template_json)
                VALUES (?, ?, NULL, NULL, 'system', 1, 1, ?, ?)
                """,
                (
                    DEFAULT_TEMPLATE_JSON.get("title") or "Surgical Pathology Report",
                    DEFAULT_TEMPLATE_JSON.get("title") or "Surgical Pathology Report",
                    json.dumps(DEFAULT_TEMPLATE_JSON.get("sections") or {}, separators=(",", ":")),
                    default_json,
                ),
            )
        else:
            # Guarantee exactly one platform default template (cannot be deleted).
            default_row = db.execute(
                "SELECT TOP 1 id FROM report_templates WHERE is_default = 1 ORDER BY id"
            ).fetchone()
            if not default_row:
                fallback = db.execute(
                    """
                    SELECT TOP 1 id FROM report_templates
                    WHERE org_id IS NULL AND (created_by = 'system' OR created_by = '' OR created_by IS NULL)
                    ORDER BY id
                    """
                ).fetchone()
                if not fallback:
                    fallback = db.execute("SELECT TOP 1 id FROM report_templates ORDER BY id").fetchone()
                if fallback:
                    db.execute("UPDATE report_templates SET is_default = 0 WHERE is_default = 1")
                    db.execute(
                        "UPDATE report_templates SET is_default = 1, active = 1 WHERE id = ?",
                        (fallback["id"],),
                    )
            else:
                db.execute(
                    "UPDATE report_templates SET is_default = 0 WHERE is_default = 1 AND id <> ?",
                    (default_row["id"],),
                )
                db.execute(
                    "UPDATE report_templates SET active = 1 WHERE id = ?",
                    (default_row["id"],),
                )
        db.commit()


def serialize_template_row(row: Any) -> dict[str, Any]:
    item = dict(row)
    template = parse_template_json(item.get("template_json") or item.get("sections_json"))
    # Legacy rows stored sections as a JSON list of strings.
    if not item.get("template_json") and item.get("sections_json"):
        try:
            legacy = json.loads(item["sections_json"])
            if isinstance(legacy, list):
                sections = dict(template["sections"])
                for entry in legacy:
                    key = str(entry).strip().lower().replace(" ", "_")
                    if key in sections:
                        sections[key] = str(entry)
                template["sections"] = sections
        except (TypeError, json.JSONDecodeError):
            pass
    name = item.get("template_name") or item.get("name") or template.get("title") or "Report template"
    return {
        "id": item.get("id"),
        "template_name": name,
        "name": name,
        "org_id": item.get("org_id"),
        "branch_id": item.get("branch_id"),
        "created_by_user_id": item.get("created_by_user_id"),
        "created_by": item.get("created_by"),
        "created_at": item.get("created_at"),
        "updated_by": item.get("updated_by"),
        "updated_at": item.get("updated_at"),
        "active": bool(item.get("active", True)),
        "is_default": bool(item.get("is_default")),
        "template_json": template,
        "title": template.get("title"),
        "sections": template.get("sections"),
        "layout": template.get("layout"),
        "fonts": template.get("fonts"),
        "colors": template.get("colors"),
        "logo": template.get("logo"),
    }
