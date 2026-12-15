"""
Cases and Slides API.
Handles:
- Pathology Cases (CRUD, status, assign reviewer, review notes, review history)
- Whole Slide Images (WSI tiles, DeepZoom DZI, thumbnails, raster images, and QC)
"""

from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import pyodbc

from app.core.config import (
    RASTER_MAX_BYTES,
    TILE_OVERLAP,
    TILE_SIZE,
    UPLOAD_CHUNK_BYTES,
    WSI_MAX_BYTES,
)

from app.core.security import (
    ADMIN_ROLES,
    CLINICAL_READ_ROLES,
    INTAKE_ROLES,
    ROLE_PATHOLOGIST,
)
from app.services.imaging.image_validation import ImageValidationError, validate_image_file
from app.services.radiology.radiology_frames import (
    dicom_thumbnail_jpeg,
    dicom_volume_bytes,
    hu_mask_png,
    dicom_intensity_mask_png,
    nifti_calibration,
    nifti_plane_counts,
    nifti_threshold_png,
    nifti_thumbnail_jpeg,
    nifti_volume_bytes,
    render_dicom_frame,
    render_nifti_slice,
    _nifti_display_values,
    calibrated_ct_pixels,
    dicom_intensity_pixels,
)
from app.services.radiology.vessel_enhancement import cancel_job, frangi_2d, job_status, job_volume, sigma_range, start_volume_job
from app.services.platform.object_storage import delete_case_file, upload_case_file
from app.services.imaging.slide_cache import (
    DeepZoomGenerator,
    get_cached_tile,
    get_cached_wsi_slide_helper,
    openslide,
    set_cached_tile,
    slide_cache,
)


_CASE_CODE = re.compile(r"CASE-(\d+)\Z", re.IGNORECASE)
_TRAILING_DIGITS = re.compile(r"(\d{1,4})\Z")


def _short_code(value: str | None, length: int = 3) -> str:
    """Build an uppercase alphanumeric short code (padded/truncated to length)."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", str(value or "")).upper()
    if not cleaned:
        return "X" * length
    if len(cleaned) >= length:
        return cleaned[:length]
    return cleaned.ljust(length, "X")


def _sequence_from_case_id(value) -> int | None:
    text = str(value or "").strip().upper()
    match = _CASE_CODE.fullmatch(text)
    if match:
        return int(match.group(1))
    match = _TRAILING_DIGITS.search(text)
    if match:
        return int(match.group(1))
    return None


def next_case_code(existing_ids) -> str:
    """Legacy helper: next CASE-#### identifier from existing rows."""
    highest = 0
    for value in existing_ids:
        number = _sequence_from_case_id(value)
        if number is not None:
            highest = max(highest, number)
    return f"CASE-{highest + 1:04d}"


def next_case_sequence(existing_ids) -> int:
    highest = 0
    for value in existing_ids:
        number = _sequence_from_case_id(value)
        if number is not None:
            highest = max(highest, number)
    return highest + 1


def build_structured_case_id(*, org_name, branch_name, patient_id, sequence: int) -> str:
    """
    Case ID pattern:
      ORG(3) + [BR(3) if branch] + PATIENT(3) + SEQUENCE(3)
    Example with branch: GMSHEA009006
    Example without branch: GMS009006
    """
    org = _short_code(org_name, 3)
    patient = f"{int(patient_id) % 1000:03d}"
    seq = f"{int(sequence) % 1000:03d}"
    branch = _short_code(branch_name, 3) if branch_name else ""
    return f"{org}{branch}{patient}{seq}"


def slide_dzi_url(slide_id: int, file_type: str | None) -> str | None:
    """Deep Zoom descriptor for OpenSlide-backed whole-slide rows, including DICOM WSI."""
    if file_type in {"wsi", "dicom-wsi"}:
        return f"/api/slides/{slide_id}/slide.dzi"
    return None


class ReviewerChange(BaseModel):
    reviewer: str = Field(default="", max_length=120)


class StatusChange(BaseModel):
    status: str


class SlideQcUpdate(BaseModel):
    qc_status: str | None = None
    qc_missing_tissue: bool = False
    qc_blur: bool = False
    qc_scan_artifact: bool = False
    qc_incorrect_label: bool = False
    qc_unusual_staining: bool = False
    qc_note: str = Field(default="", max_length=4000)


class ReviewNoteCreate(BaseModel):
    note: str = Field(min_length=1, max_length=4000)


class SlideUpdate(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    stain: str = Field(default="", max_length=120)
    specimen_description: str = Field(default="", max_length=1000)


def create_cases_router(
    connect,
    require_roles,
    get_current_user,
    uploads_dir: Path,
    get_case_fn,
    get_slide_fn,
    require_assigned_case_fn,
    stored_path_fn,
    audit,
):
    router = APIRouter()
    pathologist_and_ops = INTAKE_ROLES + [ROLE_PATHOLOGIST]

    def _nonblank(value: str, field_name: str):
        val = value.strip()
        if not val:
            raise HTTPException(400, f"{field_name} cannot be blank")
        return val

    def _validated_case_id(value: str):
        val = value.strip()
        if not val or len(val) > 80:
            raise HTTPException(400, "Case ID must be 1 to 80 characters")
        return val

    def _case_number(value) -> int | None:
        return _sequence_from_case_id(value)

    def _existing_case_sequences(db, *, lock=False):
        lock_hint = " WITH (TABLOCKX, HOLDLOCK)" if lock else ""
        numbered = []
        for row in db.execute(f"SELECT case_id FROM cases{lock_hint}").fetchall():
            number = _case_number(row["case_id"])
            if number is not None:
                numbered.append(number)
        for row in db.execute("SELECT accession_number FROM accessions").fetchall():
            number = _case_number(row["accession_number"])
            if number is not None:
                numbered.append(number)
        for row in db.execute("SELECT details FROM audit_log WHERE action = 'case.delete'").fetchall():
            try:
                number = _case_number(json.loads(row["details"] or "{}").get("case_id"))
            except (TypeError, json.JSONDecodeError):
                number = None
            if number is not None:
                numbered.append(number)
        return numbered

    def _org_branch_for_user(db, user: dict):
        org_name = None
        branch_name = None
        org_num = user.get("org_num")
        branch_num = user.get("branch_num")
        if org_num is not None:
            org = db.execute(
                "SELECT organization_name FROM organization WHERE organization_number = ? AND ISNULL(is_deleted, 0) = 0",
                (org_num,),
            ).fetchone()
            if org:
                org_name = org["organization_name"]
        if branch_num is not None:
            branch = db.execute(
                """SELECT branch_name FROM organization_branches
                   WHERE branch_number = ? AND (? IS NULL OR organization_number = ?) AND ISNULL(is_deleted, 0) = 0""",
                (branch_num, org_num, org_num),
            ).fetchone()
            if branch:
                branch_name = branch["branch_name"]
        return org_name, branch_name

    def _case_id_is_taken(db, case_code: str) -> bool:
        code = str(case_code or "").strip()
        if not code:
            return False
        if db.execute("SELECT 1 AS ok FROM cases WHERE case_id = ?", (code,)).fetchone():
            return True
        if db.execute("SELECT 1 AS ok FROM accessions WHERE accession_number = ?", (code,)).fetchone():
            return True
        return False

    def _next_sequence_for_prefix(db, prefix: str, *, lock=False) -> int:
        """Next free 3-digit sequence for a patient/org case-id prefix."""
        lock_hint = " WITH (TABLOCKX, HOLDLOCK)" if lock else ""
        prefix = str(prefix or "").strip().upper()
        highest = 0
        patterns = [
            (f"SELECT case_id AS value FROM cases{lock_hint} WHERE case_id LIKE ?", f"{prefix}%"),
            ("SELECT accession_number AS value FROM accessions WHERE accession_number LIKE ?", f"{prefix}%"),
        ]
        for sql, like in patterns:
            for row in db.execute(sql, (like,)).fetchall():
                value = str(row["value"] or "").strip().upper()
                if not value.startswith(prefix):
                    continue
                suffix = value[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        for row in db.execute("SELECT details FROM audit_log WHERE action = 'case.delete'").fetchall():
            try:
                value = str(json.loads(row["details"] or "{}").get("case_id") or "").strip().upper()
            except (TypeError, json.JSONDecodeError):
                value = ""
            if value.startswith(prefix):
                suffix = value[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return highest + 1

    def _compose_case_id(db, user: dict, patient_id: int, *, lock=False) -> str:
        patient = db.execute(
            "SELECT id, patient_identifier FROM patients WHERE id = ?",
            (patient_id,),
        ).fetchone()
        if not patient:
            raise HTTPException(404, "Patient not found")
        # Prefer PatientID + case sequence when patient already uses the structured pattern.
        ident = str(patient["patient_identifier"] or "").strip().upper()
        if ident and not ident.startswith("PAT-") and re.fullmatch(r"[A-Z0-9]{3,9}\d{3}", ident):
            prefix = ident
        else:
            org_name, branch_name = _org_branch_for_user(db, user)
            match = re.search(r"(\d{3,})\Z", ident)
            patient_digits = int(match.group(1)) if match else int(patient_id)
            # Prefix without sequence so we can allocate the next free suffix.
            org = _short_code(org_name or "ORG", 3)
            branch = _short_code(branch_name, 3) if branch_name else ""
            prefix = f"{org}{branch}{patient_digits % 1000:03d}"

        sequence = _next_sequence_for_prefix(db, prefix, lock=lock)
        for _ in range(1000):
            case_code = f"{prefix}{sequence % 1000:03d}"
            if not _case_id_is_taken(db, case_code):
                return case_code
            sequence += 1
        raise HTTPException(409, "Could not allocate a unique case ID for this patient")

    def _next_case_id(db, *, lock=False, user=None, patient_id=None):
        if user is not None and patient_id is not None:
            return _compose_case_id(db, user, int(patient_id), lock=lock)
        numbered = _existing_case_sequences(db, lock=lock)
        if not numbered:
            return "CASE-0001"
        return f"CASE-{max(numbered) + 1:04d}"

    def _append_history(db, case_pk, change_type, previous, new, actor):
        db.execute(
            """INSERT INTO case_review_history
               (case_id, change_type, previous_value, new_value, actor)
               VALUES (?, ?, ?, ?, ?)""",
            (case_pk, change_type, previous, new, actor),
        )

    def serialize_slide(row):
        item = dict(row)
        base = f"/api/slides/{item['id']}"
        item["image_url"] = f"{base}/image" if item["file_type"] == "raster" else None
        item["thumbnail_url"] = f"{base}/thumbnail"
        item["dzi_url"] = slide_dzi_url(item["id"], item.get("file_type"))
        for bool_field in ("qc_missing_tissue", "qc_blur", "qc_scan_artifact", "qc_incorrect_label", "qc_unusual_staining"):
            if bool_field in item and item[bool_field] is not None:
                item[bool_field] = bool(item[bool_field])
        return item

    def serialize_case(row, include_slides=True):
        item = dict(row)
        if include_slides:
            with closing(connect()) as db:
                slides = db.execute("SELECT * FROM slides WHERE case_id = ? ORDER BY id", (row["id"],)).fetchall()
                notes = db.execute("SELECT * FROM case_review_notes WHERE case_id = ? ORDER BY id DESC", (row["id"],)).fetchall()
                history = db.execute("SELECT * FROM case_review_history WHERE case_id = ? ORDER BY id DESC", (row["id"],)).fetchall()
                patient = db.execute(
                    """SELECT TOP 1 p.display_label, p.patient_identifier, p.medical_record_number
                       FROM accessions a
                       JOIN patients p ON p.id = a.patient_id
                       WHERE a.case_id = ?
                       ORDER BY a.created_at DESC""",
                    (row["id"],),
                ).fetchone()
            item["slides"] = [serialize_slide(slide) for slide in slides]
            item["slide_count"] = len(slides)
            item["review_notes"] = [dict(note) for note in notes]
            item["review_history"] = [dict(entry) for entry in history]
            if patient:
                item["patient_name"] = patient["display_label"]
                item["patient_identifier"] = patient["patient_identifier"]
                item["medical_record_number"] = patient["medical_record_number"]
        return item

    def require_wsi_slide(slide_id: int):
        row = get_slide_fn(slide_id)
        if row["file_type"] not in {"wsi", "dicom-wsi"}:
            raise HTTPException(400, "Slide is not a whole-slide image")
        path = stored_path_fn(row["filename"])
        if not path.is_file():
            raise HTTPException(404, "Whole-slide image file is missing")
        if openslide is None:
            raise HTTPException(503, "OpenSlide is unavailable. Install openslide-python and the native OpenSlide library.")
        return row, path

    def get_cached_wsi(slide_id: int):
        return get_cached_wsi_slide_helper(slide_id, require_wsi_slide)

    def first_slide(case_pk: int):
        get_case_fn(case_pk)
        with closing(connect()) as db:
            row = db.execute("SELECT TOP 1 * FROM slides WHERE case_id = ? ORDER BY id", (case_pk,)).fetchone()
        if row is None:
            raise HTTPException(404, "Case has no slides")
        return row

    def raster_response(row):
        if row["file_type"] != "raster":
            raise HTTPException(400, "Whole-slide images are available through the tile API")
        path = stored_path_fn(row["filename"])
        if not path.is_file():
            raise HTTPException(404, "Image file is missing")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})

    async def _save_stream(upload: UploadFile, path: Path, limit: int):
        written = 0
        try:
            with path.open("xb") as output:
                while chunk := await upload.read(UPLOAD_CHUNK_BYTES):
                    written += len(chunk)
                    if written > limit:
                        raise HTTPException(413, f"Whole-slide image exceeds the {limit // 1048576} MB limit")
                    output.write(chunk)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            await upload.close()
        if not written:
            path.unlink(missing_ok=True)
            raise HTTPException(400, "Uploaded file is empty")
        return written

    # Align with Create Case accept list and validate_image_file
    _WSI_SUFFIXES = {".svs", ".tif", ".tiff", ".ndpi", ".mrxs", ".scn"}
    _RASTER_SUFFIXES = {".jpg", ".jpeg", ".png"}
    _VOLUME_SUFFIXES = {".dcm", ".dicom", ".nii", ".nii.gz", ".nrrd", ".nhdr"}
    _ALLOWED_UPLOAD_SUFFIXES = _RASTER_SUFFIXES | _WSI_SUFFIXES | _VOLUME_SUFFIXES

    def _upload_suffix(filename: str | None) -> str:
        name = Path(filename or "").name.lower()
        if name.endswith(".nii.gz"):
            return ".nii.gz"
        return Path(name).suffix.lower()

    async def validate_and_store(upload: UploadFile):
        suffix = _upload_suffix(upload.filename)
        if suffix not in _ALLOWED_UPLOAD_SUFFIXES:
            await upload.close()
            raise HTTPException(400, "Upload a JPG, PNG, SVS, TIFF, DCM, or NII file")
        is_wsi = suffix in _WSI_SUFFIXES
        is_volume = suffix in _VOLUME_SUFFIXES
        if is_wsi and openslide is None:
            await upload.close()
            raise HTTPException(503, "WSI upload requires OpenSlide. Install openslide-python or configure OPENSLIDE_PATH.")
        # Storage Guard: Prevent ingestion if storage free space is critically low (< 256 MB)
        try:
            usage = shutil.disk_usage(uploads_dir)
            if usage.free < 256 * 1024 * 1024:
                await upload.close()
                raise HTTPException(507, "Insufficient storage capacity to accept whole-slide images")
        except HTTPException:
            raise
        except Exception:
            pass

        filename = f"{uuid4().hex}{suffix}"
        path = stored_path_fn(filename)
        try:
            await _save_stream(upload, path, WSI_MAX_BYTES if (is_wsi or is_volume) else RASTER_MAX_BYTES)
            validation = validate_image_file(path, openslide)
        except ImageValidationError as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(400, str(exc)) from exc
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return filename, validation

    def patient_storage_identity(case_pk: int) -> tuple[str | None, str | None]:
        with closing(connect()) as db:
            row = db.execute(
                """SELECT TOP 1 p.cnic, p.display_label
                   FROM accessions a
                   JOIN patients p ON p.id = a.patient_id
                   WHERE a.case_id = ?
                   ORDER BY a.id DESC""",
                (case_pk,),
            ).fetchone()
        if not row:
            return None, None
        return row["cnic"], row["display_label"]

    def publish_slide_file(case_pk: int, filename: str) -> str | None:
        cnic, patient_name = patient_storage_identity(case_pk)
        return upload_case_file(stored_path_fn(filename), cnic, filename, patient_name)

    async def add_slide_record(case_pk, image, label, stain="", specimen_description="", prepared_slide_id=None, block_id=None):
        get_case_fn(case_pk)
        label = label.strip()
        if not label or len(label) > 120:
            raise HTTPException(400, "Slide label must be 1 to 120 characters")
        stored = await validate_and_store(image)
        filename, validation = stored
        remote_key = None
        try:
            remote_key = publish_slide_file(case_pk, filename)
        except Exception:
            stored_path_fn(filename).unlink(missing_ok=True)
            raise
        qc_meta = validation.get("image_qc") or {}
        qc_status_init = "Flagged" if qc_meta.get("qc_status") == "Flagged" else "Passed"
        qc_blur_flag = 1 if not qc_meta.get("is_sharp", True) else 0
        qc_tissue_flag = 1 if not qc_meta.get("has_tissue", True) else 0
        qc_note_init = "; ".join(qc_meta.get("flags") or []) if qc_meta.get("flags") else "Automated optical QC passed"
        try:
            with closing(connect()) as db:
                duplicate = db.execute("""
                    SELECT TOP 1 iv.stored_filename, c.case_id AS case_code
                    FROM image_versions iv
                    JOIN slides s ON s.id = iv.slide_id
                    JOIN cases c ON c.id = s.case_id
                    WHERE iv.checksum_sha256 = ?
                """, (validation["checksum_sha256"],)).fetchone()
                if duplicate:
                    case_ref = duplicate["case_code"] if duplicate.get("case_code") else "another active case"
                    raise HTTPException(409, f"Duplicate image content already exists in Case '{case_ref}'")
                case_cols = {row["COLUMN_NAME"] for row in db.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='cases'"
                ).fetchall()}
                org_num = None
                if "org_num" in case_cols:
                    case_meta = db.execute("SELECT org_num FROM cases WHERE id=?", (case_pk,)).fetchone()
                    org_num = case_meta["org_num"] if case_meta else None
                asset_id = None
                if db.execute("SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='imaging_assets'").fetchone():
                    asset_cur = db.execute(
                        """INSERT INTO imaging_assets (org_num, case_id, modality, file_format, storage_uri, file_size, checksum, status)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 'Ready')""",
                        (
                            org_num,
                            case_pk,
                            validation.get("file_type") or "pathology",
                            validation.get("format") or validation.get("file_type") or "unknown",
                            filename,
                            validation["file_size"],
                            validation.get("checksum_sha256"),
                        ),
                    )
                    asset_id = asset_cur.lastrowid
                slide_cols = {row["COLUMN_NAME"] for row in db.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='slides'"
                ).fetchall()}
                cols = [
                    "case_id", "label", "stain", "specimen_description", "filename", "file_type",
                    "format", "file_size", "width", "height", "level_count", "upload_state",
                    "qc_status", "qc_blur", "qc_missing_tissue", "qc_note", "qc_actor", "qc_timestamp",
                    "prepared_slide_id", "block_id",
                ]
                vals = [
                    case_pk, label, stain.strip(), specimen_description.strip(), filename,
                    validation["file_type"], validation["format"], validation["file_size"],
                    validation["width"], validation["height"], validation["level_count"], "ready",
                    qc_status_init, qc_blur_flag, qc_tissue_flag, qc_note_init,
                    "System Automated QC", None, prepared_slide_id, block_id,
                ]
                # qc_timestamp uses SYSUTCDATETIME() — rebuild insert carefully
                if "org_num" in slide_cols:
                    cols.append("org_num"); vals.append(org_num)
                if "asset_id" in slide_cols and asset_id is not None:
                    cols.append("asset_id"); vals.append(asset_id)
                # Replace literal upload_state/qc_actor/qc_timestamp handling
                sql_cols = []
                sql_placeholders = []
                sql_vals = []
                for col, val in zip(cols, vals):
                    if col == "upload_state":
                        sql_cols.append(col); sql_placeholders.append("'ready'")
                    elif col == "qc_actor":
                        sql_cols.append(col); sql_placeholders.append("?")
                        sql_vals.append(val)
                    elif col == "qc_timestamp":
                        sql_cols.append(col); sql_placeholders.append("SYSUTCDATETIME()")
                    else:
                        sql_cols.append(col); sql_placeholders.append("?"); sql_vals.append(val)
                cursor = db.execute(
                    f"INSERT INTO slides ({', '.join(sql_cols)}) VALUES ({', '.join(sql_placeholders)})",
                    tuple(sql_vals),
                )
                calibration = validation["physical_calibration"]
                pixel_size = calibration["pixel_size_microns_x"] if calibration["available"] else None
                db.execute("""INSERT INTO image_versions
                    (slide_id,version,checksum_sha256,pixel_size_microns,metadata_json,stored_filename)
                    VALUES (?,1,?,?,?,?)""",
                    (cursor.lastrowid, validation["checksum_sha256"], pixel_size, json.dumps(validation), filename))
                db.commit()
                row = db.execute("SELECT * FROM slides WHERE id = ?", (cursor.lastrowid,)).fetchone()
        except Exception:
            stored_path_fn(filename).unlink(missing_ok=True)
            if remote_key:
                cnic, patient_name = patient_storage_identity(case_pk)
                delete_case_file(cnic, filename, patient_name)
            raise
        return row

    # --- Cases Endpoints ---

    @router.get("/api/reviewers", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def list_reviewers():
        """Return the active pathologists who can be assigned to a case."""
        with closing(connect()) as db:
            rows = db.execute(
                """SELECT id, username, display_name
                   FROM users
                   WHERE role = ? AND is_active = 1
                   ORDER BY display_name, username""",
                (ROLE_PATHOLOGIST,),
            ).fetchall()
        return [dict(row) for row in rows]

    @router.get("/api/cases", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def list_cases(
        status_filter: str | None = Query(None, alias="status"),
        reviewer: str | None = Query(None),
        search: str | None = Query(None),
        assigned_to_me: bool = Query(False),
        sort_by: str = Query("created_at"),
        sort_direction: str = Query("desc"),
        limit: int | None = Query(None, ge=1, le=100),
        offset: int = Query(0, ge=0),
        date_from: date | None = Query(None),
        date_to: date | None = Query(None),
        current_user: dict = Depends(get_current_user),
    ):
        clauses = []
        params = []
        assigned_reviewer_clause = "(LOWER(CAST(reviewer AS NVARCHAR(MAX))) = LOWER(?) OR LOWER(CAST(reviewer AS NVARCHAR(MAX))) = LOWER(?))"
        if current_user["role"] == "Pathologist" or assigned_to_me:
            clauses.append(assigned_reviewer_clause)
            params.extend([current_user["username"], current_user["display_name"]])
        # Some existing deployments still use SQL Server TEXT columns for case
        # metadata. Cast textual fields before filtering or sorting so the API
        # remains compatible while the schema is migrated gradually.
        allowed_sorts = {
            "created_at": "created_at",
            "case_id": "CAST(case_id AS NVARCHAR(255))",
            "status": "CAST(status AS NVARCHAR(100))",
            "reviewer": "CAST(reviewer AS NVARCHAR(255))",
        }
        if sort_by not in allowed_sorts:
            raise HTTPException(400, "Unsupported case sort field")
        if sort_direction.lower() not in {"asc", "desc"}:
            raise HTTPException(400, "Sort direction must be asc or desc")
        order_by = f"{allowed_sorts[sort_by]} {sort_direction.upper()}, id DESC"
        if status_filter:
            if status_filter not in {"New", "In Review", "Reviewed"}:
                raise HTTPException(400, "Status must be New, In Review, or Reviewed")
            clauses.append("CAST(status AS NVARCHAR(100)) = ?")
            params.append(status_filter)

        if date_from:
            clauses.append("created_at >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("created_at < ?")
            params.append(date_to + timedelta(days=1))

        if reviewer is not None:
            if reviewer.strip() == "":
                clauses.append("CAST(reviewer AS NVARCHAR(255)) = ''")
            else:
                clauses.append("LOWER(CAST(reviewer AS NVARCHAR(MAX))) = LOWER(?)")
                params.append(reviewer.strip())

        if search and search.strip():
            search_term = f"%{search.strip()}%"
            clauses.append("(CAST(case_id AS NVARCHAR(255)) LIKE ? OR CAST(description AS NVARCHAR(MAX)) LIKE ?)")
            params.extend([search_term, search_term])

        with closing(connect()) as db:
            from app.core.org_scope import is_super_admin, user_org_num, column_exists
            if column_exists(db, "cases", "org_num") and not is_super_admin(current_user):
                org = user_org_num(current_user)
                if org is not None:
                    clauses.append("(org_num = ? OR org_num IS NULL)")
                    params.append(org)
            where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
            if limit is None:
                rows = db.execute(f"SELECT * FROM cases{where} ORDER BY {order_by}", params).fetchall()
                return [serialize_case(row) for row in rows]
            total = db.execute(f"SELECT COUNT(*) AS total FROM cases{where}", params).fetchone()["total"]
            rows = db.execute(
                f"SELECT * FROM cases{where} ORDER BY {order_by} OFFSET ? ROWS FETCH NEXT ? ROWS ONLY",
                [*params, offset, limit],
            ).fetchall()
        return {"items": [serialize_case(row) for row in rows], "total": total, "limit": limit, "offset": offset}

    @router.get("/api/cases/next-id", dependencies=[Depends(require_roles(INTAKE_ROLES))])
    def next_case_id(patient_id: int | None = None, current_user: dict = Depends(get_current_user)):
        with closing(connect()) as db:
            if patient_id is not None:
                case_code = _compose_case_id(db, current_user, patient_id, lock=False)
                org_name, branch_name = _org_branch_for_user(db, current_user)
                return {
                    "case_id": case_code,
                    "pattern": {
                        "organization": _short_code(org_name or "ORG", 3),
                        "branch": _short_code(branch_name, 3) if branch_name else None,
                        "patient": f"{int(patient_id) % 1000:03d}",
                    },
                }
            rows = db.execute("SELECT case_id FROM cases").fetchall()
        return {"case_id": next_case_code(row["case_id"] for row in rows)}

    @router.get("/api/cases/{case_pk}", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def case_detail(case_pk: int, current_user: dict = Depends(get_current_user)):
        case = get_case_fn(case_pk)
        require_assigned_case_fn(case, current_user)
        return serialize_case(case)

    @router.post("/api/cases", status_code=201, dependencies=[Depends(require_roles(INTAKE_ROLES))])
    async def create_case(
        case_id: str = Form(""),
        patient_id: int | None = Form(None),
        description: str = Form(""),
        image: UploadFile | None = File(None),
        slide_label: str = Form("Slide 1"),
        stain: str = Form(""),
        specimen_description: str = Form(""),
        current_user: dict = Depends(get_current_user),
    ):
        if image is None or not getattr(image, "filename", None):
            raise HTTPException(
                status_code=400,
                detail="Upload at least one slide or imaging file to create a case",
            )
        creator = (current_user.get("display_name") or current_user.get("username") or "").strip()
        case_pk = None
        case_code = None
        last_integrity_error = None
        for attempt in range(5):
            try:
                with closing(connect()) as db:
                    if patient_id is not None:
                        case_code = _compose_case_id(db, current_user, int(patient_id), lock=True)
                    elif case_id.strip():
                        case_code = _validated_case_id(case_id)
                        if _case_id_is_taken(db, case_code):
                            raise HTTPException(409, "Case ID already exists")
                    else:
                        case_code = _next_case_id(db, lock=True)
                    columns = {row["name"] for row in db.execute(
                        "SELECT COLUMN_NAME as name FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='cases'"
                    ).fetchall()}
                    org_num = current_user.get("org_num")
                    branch_num = current_user.get("branch_num")
                    insert_cols = ["case_id", "description", "filename", "file_type", "format", "width", "height", "file_size"]
                    insert_vals = [case_code, description.strip(), "", "raster", None, None, None, None]
                    if "created_by" in columns:
                        insert_cols.append("created_by")
                        insert_vals.append(creator)
                    if "patient_id" in columns and patient_id is not None:
                        insert_cols.append("patient_id")
                        insert_vals.append(int(patient_id))
                        if "org_num" in columns:
                            patient_org = db.execute(
                                "SELECT org_num FROM patients WHERE id=?", (int(patient_id),)
                            ).fetchone()
                            if patient_org and patient_org["org_num"] is not None:
                                org_num = patient_org["org_num"]
                    if "org_num" in columns and org_num is not None:
                        insert_cols.append("org_num")
                        insert_vals.append(org_num)
                    if "branch_num" in columns and branch_num is not None:
                        insert_cols.append("branch_num")
                        insert_vals.append(branch_num)
                    placeholders = ", ".join("?" for _ in insert_cols)
                    cursor = db.execute(
                        f"INSERT INTO cases ({', '.join(insert_cols)}) VALUES ({placeholders})",
                        tuple(insert_vals),
                    )
                    case_pk = cursor.lastrowid
                    if patient_id is not None:
                        from app.services.patient.patient_test_link import ensure_patient_test_for_case

                        ensure_patient_test_for_case(
                            db,
                            patient_id=int(patient_id),
                            case_pk=case_pk,
                            case_code=case_code,
                            description=description.strip(),
                            actor_username=(current_user.get("username") or creator or "system"),
                        )
                        # Ensure accession bridge stays consistent when present
                        accession = db.execute(
                            "SELECT TOP 1 id, patient_id FROM accessions WHERE case_id=?",
                            (case_pk,),
                        ).fetchone()
                        if accession and accession["patient_id"] not in (None, int(patient_id)):
                            raise HTTPException(409, "Case accession is linked to another patient")
                    db.commit()
                last_integrity_error = None
                break
            except HTTPException:
                raise
            except pyodbc.IntegrityError as exc:
                last_integrity_error = exc
                case_pk = None
                # Stale preview IDs / orphaned accessions can collide; allocate again.
                if patient_id is None:
                    raise HTTPException(409, "Case ID already exists") from exc
                continue
        if last_integrity_error is not None or case_pk is None:
            raise HTTPException(409, "Case ID already exists") from last_integrity_error

        try:
            slide = await add_slide_record(case_pk, image, slide_label, stain, specimen_description)
            with closing(connect()) as db:
                db.execute(
                    """UPDATE cases SET filename=?, file_type=?, format=?, width=?, height=?, file_size=?
                       WHERE id=?""",
                    (slide["filename"], slide["file_type"], slide["format"], slide["width"],
                     slide["height"], slide["file_size"], case_pk),
                )
                db.commit()
        except Exception:
            with closing(connect()) as db:
                try:
                    db.execute(
                        "DELETE FROM patient_test_results WHERE test_id IN (SELECT id FROM patient_tests WHERE case_id=?)",
                        (case_pk,),
                    )
                    db.execute("DELETE FROM patient_tests WHERE case_id = ?", (case_pk,))
                except Exception:
                    pass
                db.execute("DELETE FROM cases WHERE id = ?", (case_pk,))
                db.commit()
            raise
        return serialize_case(get_case_fn(case_pk))

    @router.delete("/api/cases/{case_pk}/abort-create", status_code=204, dependencies=[Depends(require_roles(INTAKE_ROLES))])
    def abort_create(case_pk: int, current_user: dict = Depends(get_current_user)):
        """Remove a just-created case when slide/imaging upload fails (duplicate content, etc.)."""
        filenames = []
        cloud_identity = (None, None)
        with closing(connect()) as db:
            case = db.execute("SELECT id, case_id, filename, status FROM cases WHERE id = ?", (case_pk,)).fetchone()
            if not case:
                return Response(status_code=204)
            if str(case["status"] or "").strip() not in {"", "New"}:
                raise HTTPException(409, "Only a newly created case can be aborted")
            finalized = db.execute(
                "SELECT COUNT(*) AS n FROM reports WHERE case_id = ? AND status = 'Finalized'",
                (case_pk,),
            ).fetchone()["n"]
            if finalized:
                raise HTTPException(409, "Cannot abort a case that has finalized reports")
            owner = db.execute(
                """SELECT TOP 1 p.cnic, p.display_label
                   FROM accessions a JOIN patients p ON p.id = a.patient_id
                   WHERE a.case_id = ? ORDER BY a.id DESC""",
                (case_pk,),
            ).fetchone()
            if owner:
                cloud_identity = (owner["cnic"], owner["display_label"])
            slides = db.execute("SELECT id, filename FROM slides WHERE case_id = ?", (case_pk,)).fetchall()
            slide_ids = [row["id"] for row in slides]
            filenames.extend(row["filename"] for row in slides if row.get("filename"))
            if case.get("filename"):
                filenames.append(case["filename"])
            if slide_ids:
                marks = ",".join("?" for _ in slide_ids)
                versions = db.execute(
                    f"SELECT id, stored_filename FROM image_versions WHERE slide_id IN ({marks})",
                    tuple(slide_ids),
                ).fetchall()
                version_ids = [row["id"] for row in versions]
                filenames.extend(row["stored_filename"] for row in versions if row.get("stored_filename"))
                db.execute(
                    f"UPDATE report_findings SET annotation_id=NULL WHERE annotation_id IN "
                    f"(SELECT id FROM annotations WHERE slide_id IN ({marks}))",
                    tuple(slide_ids),
                )
                db.execute(
                    f"DELETE FROM annotation_revisions WHERE annotation_id IN "
                    f"(SELECT id FROM annotations WHERE slide_id IN ({marks}))",
                    tuple(slide_ids),
                )
                db.execute(f"DELETE FROM annotations WHERE slide_id IN ({marks})", tuple(slide_ids))
                db.execute(
                    f"UPDATE annotations SET source_ai_result_id=NULL WHERE source_ai_result_id IN "
                    f"(SELECT r.id FROM ai_results r JOIN ai_jobs j ON j.id=r.ai_job_id WHERE j.slide_id IN ({marks}))",
                    tuple(slide_ids),
                )
                db.execute(
                    f"DELETE FROM ai_results WHERE ai_job_id IN (SELECT id FROM ai_jobs WHERE slide_id IN ({marks}))",
                    tuple(slide_ids),
                )
                db.execute(f"DELETE FROM ai_jobs WHERE slide_id IN ({marks})", tuple(slide_ids))
                try:
                    db.execute(f"DELETE FROM ai_analyses WHERE slide_id IN ({marks})", tuple(slide_ids))
                except Exception:
                    pass
                if version_ids:
                    vmarks = ",".join("?" for _ in version_ids)
                    db.execute(
                        f"UPDATE annotations SET image_version_id=NULL WHERE image_version_id IN ({vmarks})",
                        tuple(version_ids),
                    )
                    db.execute(
                        f"DELETE FROM image_metadata_revisions WHERE image_version_id IN ({vmarks})",
                        tuple(version_ids),
                    )
                db.execute(f"DELETE FROM viewer_bookmarks WHERE slide_id IN ({marks})", tuple(slide_ids))
                db.execute(f"DELETE FROM viewer_preferences WHERE slide_id IN ({marks})", tuple(slide_ids))
                db.execute(f"DELETE FROM slide_qc_history WHERE slide_id IN ({marks})", tuple(slide_ids))
                try:
                    db.execute(f"DELETE FROM dbo.qc_analyses WHERE slide_id IN ({marks})", tuple(slide_ids))
                except Exception:
                    pass
                db.execute(f"DELETE FROM image_versions WHERE slide_id IN ({marks})", tuple(slide_ids))
                db.execute(f"DELETE FROM slides WHERE id IN ({marks})", tuple(slide_ids))
            try:
                db.execute("DELETE FROM ai_analyses WHERE case_id = ?", (case_pk,))
            except Exception:
                pass
            db.execute("DELETE FROM report_findings WHERE report_id IN (SELECT id FROM reports WHERE case_id=?)", (case_pk,))
            db.execute("DELETE FROM report_reviews WHERE report_id IN (SELECT id FROM reports WHERE case_id=?)", (case_pk,))
            db.execute("DELETE FROM reports WHERE case_id = ?", (case_pk,))
            db.execute("DELETE FROM case_review_notes WHERE case_id = ?", (case_pk,))
            db.execute("DELETE FROM case_review_history WHERE case_id = ?", (case_pk,))
            db.execute("DELETE FROM case_consultations WHERE case_id = ?", (case_pk,))
            db.execute("DELETE FROM research_folder_members WHERE case_id = ?", (case_pk,))
            db.execute("DELETE FROM case_links WHERE case_id = ? OR related_case_id = ?", (case_pk, case_pk))
            db.execute("DELETE FROM case_operations WHERE source_case_id = ? OR target_case_id = ?", (case_pk, case_pk))
            db.execute("UPDATE accessions SET case_id = NULL WHERE case_id = ?", (case_pk,))
            db.execute("UPDATE ingestion_jobs SET matched_case_id = NULL WHERE matched_case_id = ?", (case_pk,))
            db.execute("UPDATE reconciliation_items SET resolved_case_id = NULL WHERE resolved_case_id = ?", (case_pk,))
            try:
                db.execute(
                    "DELETE FROM patient_test_results WHERE test_id IN (SELECT id FROM patient_tests WHERE case_id=?)",
                    (case_pk,),
                )
                db.execute("DELETE FROM patient_tests WHERE case_id = ?", (case_pk,))
            except Exception:
                pass
            db.execute("DELETE FROM cases WHERE id = ?", (case_pk,))
            db.commit()

        deleted_dir = (uploads_dir / "_deleted_cases").resolve()
        deleted_dir.mkdir(parents=True, exist_ok=True)
        upload_root = uploads_dir.resolve()
        for filename in set(filenames):
            source = (uploads_dir / filename).resolve()
            if upload_root not in source.parents:
                continue
            if source.is_dir():
                shutil.rmtree(source, ignore_errors=True)
                continue
            if not source.is_file():
                continue
            try:
                destination = deleted_dir / f"{case_pk}_{source.name}"
                if destination.exists():
                    destination = deleted_dir / f"{case_pk}_{uuid4().hex}_{source.name}"
                shutil.move(str(source), str(destination))
            except OSError:
                pass
            delete_case_file(cloud_identity[0], filename, cloud_identity[1])
        return Response(status_code=204)

    @router.patch("/api/cases/{case_pk}/reviewer", dependencies=[Depends(require_roles(INTAKE_ROLES))])
    def assign_reviewer(case_pk: int, change: ReviewerChange, current_user: dict = Depends(get_current_user)):
        case = get_case_fn(case_pk)
        require_assigned_case_fn(case, current_user)
        actor = current_user["display_name"]
        reviewer = change.reviewer.strip()
        previous = case["reviewer"]
        if reviewer == previous:
            raise HTTPException(400, "Reviewer is already set to that value")
        with closing(connect()) as db:
            if reviewer:
                eligible_reviewer = db.execute(
                    """SELECT id FROM users
                       WHERE username = ? AND role = ? AND is_active = 1""",
                    (reviewer, ROLE_PATHOLOGIST),
                ).fetchone()
                if eligible_reviewer is None:
                    raise HTTPException(400, "Reviewer must be an active Pathologist")
            db.execute("UPDATE cases SET reviewer = ? WHERE id = ?", (reviewer, case_pk))
            _append_history(db, case_pk, "reviewer", previous, reviewer, actor)
            db.commit()
        return serialize_case(get_case_fn(case_pk))

    @router.patch("/api/cases/{case_pk}/status", dependencies=[Depends(require_roles(pathologist_and_ops))])
    def change_case_status(case_pk: int, change: StatusChange, current_user: dict = Depends(get_current_user)):
        case = get_case_fn(case_pk)
        require_assigned_case_fn(case, current_user)
        actor = current_user["display_name"]
        new_status = change.status.strip()
        valid_statuses = {"New", "In Review", "Reviewed"}
        if new_status not in valid_statuses:
            raise HTTPException(400, "Status must be New, In Review, or Reviewed")
        current = case["status"]
        if new_status == current:
            return serialize_case(case)
        if new_status == "In Review":
            with closing(connect()) as db:
                needs_rescan = db.execute("SELECT COUNT(*) AS count FROM slides WHERE case_id = ? AND qc_status = 'Needs rescan'", (case_pk,)).fetchone()['count']
                if needs_rescan > 0:
                    raise HTTPException(409, "Cannot mark case ready for review while a slide needs a rescan")
        with closing(connect()) as db:
            db.execute("UPDATE cases SET status = ? WHERE id = ?", (new_status, case_pk))
            _append_history(db, case_pk, "status", current, new_status, actor)
            db.commit()
        return serialize_case(get_case_fn(case_pk))

    @router.get("/api/cases/{case_pk}/review-notes", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def list_review_notes(case_pk: int, current_user: dict = Depends(get_current_user)):
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        with closing(connect()) as db:
            rows = db.execute("SELECT * FROM case_review_notes WHERE case_id = ? ORDER BY id DESC", (case_pk,)).fetchall()
        return [dict(row) for row in rows]

    @router.post("/api/cases/{case_pk}/review-notes", status_code=201, dependencies=[Depends(require_roles(ADMIN_ROLES + [ROLE_PATHOLOGIST]))])
    def add_review_note(case_pk: int, review_note: ReviewNoteCreate, current_user: dict = Depends(get_current_user)):
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        author = current_user["display_name"]
        note = _nonblank(review_note.note, "Review note")
        with closing(connect()) as db:
            cursor = db.execute(
                "INSERT INTO case_review_notes (case_id, author, note) VALUES (?, ?, ?)",
                (case_pk, author, note),
            )
            db.commit()
            row = db.execute("SELECT * FROM case_review_notes WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)

    @router.get("/api/cases/{case_pk}/review-history", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def list_review_history(case_pk: int, current_user: dict = Depends(get_current_user)):
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        with closing(connect()) as db:
            rows = db.execute("SELECT * FROM case_review_history WHERE case_id = ? ORDER BY id DESC", (case_pk,)).fetchall()
        return [dict(row) for row in rows]

    # --- Slides Endpoints ---

    @router.post("/api/cases/{case_pk}/slides", status_code=201, dependencies=[Depends(require_roles(INTAKE_ROLES))])
    async def add_slide(
        case_pk: int,
        image: UploadFile = File(...),
        label: str = Form(...),
        stain: str = Form(""),
        specimen_description: str = Form(""),
        prepared_slide_id: Optional[int] = Form(None),
        block_id: Optional[int] = Form(None),
    ):
        return serialize_slide(await add_slide_record(case_pk, image, label, stain, specimen_description, prepared_slide_id, block_id))

    @router.patch("/api/slides/{slide_id}", dependencies=[Depends(require_roles(INTAKE_ROLES))])
    def update_slide(slide_id: int, update: SlideUpdate):
        get_slide_fn(slide_id)
        label = update.label.strip()
        if not label:
            raise HTTPException(400, "Slide label cannot be blank")
        with closing(connect()) as db:
            db.execute(
                """UPDATE slides SET label=?, stain=?, specimen_description=? WHERE id=?""",
                (label, update.stain.strip(), update.specimen_description.strip(), slide_id),
            )
            db.commit()
            row = db.execute("SELECT * FROM slides WHERE id = ?", (slide_id,)).fetchone()
        return serialize_slide(row)

    @router.post("/api/slides/{slide_pk}/qc", status_code=200, dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def add_slide_qc(slide_pk: int, qc: SlideQcUpdate, current_user: dict = Depends(get_current_user)):
        get_slide_fn(slide_pk)
        actor = current_user["display_name"]
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        with closing(connect()) as db:
            db.execute(
                """UPDATE slides SET 
                   qc_status = ?, qc_missing_tissue = ?, qc_blur = ?, 
                   qc_scan_artifact = ?, qc_incorrect_label = ?, qc_unusual_staining = ?, qc_note = ?, 
                   qc_actor = ?, qc_timestamp = ? 
                   WHERE id = ?""",
                (qc.qc_status, qc.qc_missing_tissue, qc.qc_blur,
                 qc.qc_scan_artifact, qc.qc_incorrect_label, qc.qc_unusual_staining, qc.qc_note,
                 actor, now, slide_pk),
            )
            db.execute(
                """INSERT INTO slide_qc_history (
                   slide_id, qc_status, qc_missing_tissue, qc_blur, 
                   qc_scan_artifact, qc_incorrect_label, qc_unusual_staining, qc_note, actor)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (slide_pk, qc.qc_status, qc.qc_missing_tissue, qc.qc_blur,
                 qc.qc_scan_artifact, qc.qc_incorrect_label, qc.qc_unusual_staining, qc.qc_note, actor),
            )
            db.commit()
        return serialize_slide(get_slide_fn(slide_pk))

    @router.get("/api/slides/{slide_id}/validation", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_validation(slide_id: int):
        get_slide_fn(slide_id)
        with closing(connect()) as db:
            version = db.execute("SELECT TOP 1 * FROM image_versions WHERE slide_id=? ORDER BY version DESC", (slide_id,)).fetchone()
        if version is None:
            raise HTTPException(404, "No validation record exists for this slide")
        result = json.loads(version["metadata_json"] or "{}")
        result["image_version"] = version["version"]
        return result

    @router.post("/api/slides/{slide_id}/versions", status_code=201, dependencies=[Depends(require_roles(INTAKE_ROLES))])
    async def reimport_slide_version(slide_id: int, image: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
        slide = get_slide_fn(slide_id)
        filename, validation = await validate_and_store(image)
        remote_key = None
        try:
            remote_key = publish_slide_file(slide["case_id"], filename)
        except Exception:
            stored_path_fn(filename).unlink(missing_ok=True)
            raise
        try:
            with closing(connect()) as db:
                previous = db.execute("SELECT TOP 1 version, checksum_sha256 FROM image_versions WHERE slide_id=? ORDER BY version DESC", (slide_id,)).fetchone()
                next_version = (previous["version"] if previous else 0) + 1
                validation["duplicate_of_previous_version"] = bool(previous and previous["checksum_sha256"] == validation["checksum_sha256"])
                calibration = validation["physical_calibration"]
                cursor = db.execute(
                    """INSERT INTO image_versions
                       (slide_id, version, checksum_sha256, source_device, pixel_size_microns, metadata_json, stored_filename)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (slide_id, next_version, validation["checksum_sha256"], "manual-reimport",
                     calibration["pixel_size_microns_x"] if calibration["available"] else None, json.dumps(validation), filename),
                )
                audit(db, current_user["username"], "image.version_import", "slide", slide_id, f"version={next_version}; image_version_id={cursor.lastrowid}")
                db.commit()
            return {"id": cursor.lastrowid, "slide_id": slide_id, "version": next_version, "stored_filename": filename, "object_key": remote_key, "validation": validation}
        except Exception:
            stored_path_fn(filename).unlink(missing_ok=True)
            if remote_key:
                cnic, patient_name = patient_storage_identity(slide["case_id"])
                delete_case_file(cnic, filename, patient_name)
            raise

    # --- WSI DeepZoom & Image Rendering Endpoints ---

    def _record_validation(case_pk, label, stain, specimen_description, filename, validation):
        with closing(connect()) as db:
            duplicate = db.execute("""
                SELECT TOP 1 c.case_id AS case_code FROM image_versions iv
                JOIN slides s ON s.id = iv.slide_id JOIN cases c ON c.id = s.case_id
                WHERE iv.checksum_sha256 = ?
            """, (validation["checksum_sha256"],)).fetchone()
            if duplicate:
                raise HTTPException(409, f"Duplicate image content already exists in Case '{duplicate.get('case_code') or 'another active case'}'")
            case_cols = {row["COLUMN_NAME"] for row in db.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='cases'"
            ).fetchall()}
            org_num = None
            patient_id = None
            if "org_num" in case_cols or "patient_id" in case_cols:
                case_meta = db.execute(
                    f"SELECT {', '.join(c for c in ('org_num', 'patient_id') if c in case_cols)} FROM cases WHERE id=?",
                    (case_pk,),
                ).fetchone()
                if case_meta:
                    keys = set(case_meta.keys()) if hasattr(case_meta, "keys") else set()
                    org_num = case_meta["org_num"] if "org_num" in keys else None
                    patient_id = case_meta["patient_id"] if "patient_id" in keys else None
            asset_id = None
            if db.execute("SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='imaging_assets'").fetchone():
                asset_cur = db.execute(
                    """INSERT INTO imaging_assets (org_num, case_id, modality, file_format, storage_uri, file_size, checksum, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'Ready')""",
                    (org_num, case_pk, validation.get("file_type") or "radiology", validation.get("format") or "unknown",
                     filename, validation["file_size"], validation.get("checksum_sha256")),
                )
                asset_id = asset_cur.lastrowid
            slide_cols = {row["COLUMN_NAME"] for row in db.execute(
                "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='slides'"
            ).fetchall()}
            cols = ["case_id", "label", "stain", "specimen_description", "filename", "file_type",
                    "format", "file_size", "width", "height", "level_count", "upload_state",
                    "qc_status", "qc_actor", "qc_timestamp"]
            placeholders = ["?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "?", "'ready'", "'Passed'", "'System Automated QC'", "SYSUTCDATETIME()"]
            vals = [case_pk, label, stain, specimen_description, filename, validation["file_type"], validation["format"],
                    validation["file_size"], validation["width"], validation["height"], validation["level_count"]]
            if "org_num" in slide_cols:
                cols.append("org_num"); placeholders.append("?"); vals.append(org_num)
            if "asset_id" in slide_cols and asset_id is not None:
                cols.append("asset_id"); placeholders.append("?"); vals.append(asset_id)
            cursor = db.execute(
                f"INSERT INTO slides ({', '.join(cols)}) VALUES ({', '.join(placeholders)})",
                tuple(vals),
            )
            slide_pk = cursor.lastrowid
            db.execute("""INSERT INTO image_versions (slide_id,version,checksum_sha256,metadata_json,stored_filename)
                VALUES (?,1,?,?,?)""", (slide_pk, validation["checksum_sha256"], json.dumps(validation), filename))
            # Link radiology DICOM studies to case/patient when present
            dicom = validation.get("dicom") or {}
            study_uid = dicom.get("study_instance_uid")
            if study_uid and db.execute("SELECT 1 AS ok FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME='dicom_studies'").fetchone():
                study_cols = {row["COLUMN_NAME"] for row in db.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='dicom_studies'"
                ).fetchall()}
                study = db.execute("SELECT id FROM dicom_studies WHERE study_instance_uid=?", (study_uid,)).fetchone()
                if study is None:
                    if {"patient_id", "case_id", "org_num"}.issubset(study_cols):
                        study_cur = db.execute(
                            "INSERT INTO dicom_studies (study_instance_uid, patient_id, case_id, org_num, modality, asset_id) VALUES (?,?,?,?,?,?)",
                            (study_uid, patient_id, case_pk, org_num, dicom.get("modality") or validation.get("modality"), asset_id),
                        )
                        study_id = study_cur.lastrowid
                    else:
                        study_cur = db.execute("INSERT INTO dicom_studies (study_instance_uid) VALUES (?)", (study_uid,))
                        study_id = study_cur.lastrowid
                else:
                    study_id = study["id"]
                    if "case_id" in study_cols:
                        db.execute(
                            "UPDATE dicom_studies SET case_id=COALESCE(case_id,?), patient_id=COALESCE(patient_id,?), org_num=COALESCE(org_num,?), asset_id=COALESCE(asset_id,?) WHERE id=?",
                            (case_pk, patient_id, org_num, asset_id, study_id),
                        )
                series_uid = dicom.get("series_instance_uid") or f"{study_uid}.series"
                sop_class = validation.get("sop_class_uid") or dicom.get("sop_class_uid") or "1.2.840.10008.5.1.4.1.1.2"
                if series_uid:
                    existing_series = db.execute(
                        "SELECT id FROM dicom_series WHERE series_instance_uid=?", (series_uid,)
                    ).fetchone()
                    if existing_series:
                        db.execute("UPDATE dicom_series SET slide_id=COALESCE(slide_id,?) WHERE id=?", (slide_pk, existing_series["id"]))
                    else:
                        db.execute(
                            "INSERT INTO dicom_series (study_id, series_instance_uid, slide_id, sop_class_uid) VALUES (?,?,?,?)",
                            (study_id, series_uid, slide_pk, sop_class),
                        )
            db.commit()
            return db.execute("SELECT * FROM slides WHERE id = ?", (slide_pk,)).fetchone()

    @router.post("/api/cases/{case_pk}/imaging", dependencies=[Depends(require_roles(INTAKE_ROLES))])
    async def add_imaging_series(case_pk: int, label: str = Form("Imaging"), files: list[UploadFile] = File(...), current_user: dict = Depends(get_current_user)):
        get_case_fn(case_pk)
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        if not files:
            raise HTTPException(400, "Choose at least one DICOM or NIfTI file")
        folder_name = uuid4().hex
        folder = stored_path_fn(folder_name)
        folder.mkdir(parents=True, exist_ok=False)
        try:
            for upload in files:
                name = Path(upload.filename or "image").name
                if name.lower().endswith(".nii.gz"):
                    suffix = ".nii.gz"
                else:
                    suffix = Path(name).suffix.lower()
                if suffix not in {".dcm", ".dicom", ".nii", ".nii.gz", ".nrrd", ".nhdr"} and not name.lower().endswith(".nii.gz") and suffix:
                    raise HTTPException(400, f"{name} is not a DICOM, NIfTI, or NRRD file")
                target = folder / name
                await _save_stream(upload, target, WSI_MAX_BYTES)
            members = list(folder.iterdir())
            def _nrrd_header(path: Path) -> bool:
                if path.suffix.lower() in {".nrrd", ".nhdr"}:
                    return True
                try:
                    with path.open("rb") as handle:
                        return handle.read(4) == b"NRRD"
                except OSError:
                    return False

            nrrd_header = next((path for path in members if _nrrd_header(path)), None)
            validation = validate_image_file(folder if any(path.suffix.lower() in {".dcm", ".dicom"} or _dicom_magic(path) for path in members) else (nrrd_header or members[0]), openslide)
            anchor = Path(validation.get("anchor") or next(folder.iterdir()))
            filename = f"{folder_name}/{anchor.name}"
            row = _record_validation(case_pk, label.strip() or "Imaging", "", "", filename, validation)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return serialize_slide(row)

    def _dicom_magic(path: Path) -> bool:
        try:
            return path.read_bytes()[128:132] == b"DICM"
        except OSError:
            return False

    def _radiology_record(slide_id: int, current_user):
        slide = get_slide_fn(slide_id)
        require_assigned_case_fn(get_case_fn(slide["case_id"]), current_user)
        if slide["file_type"] not in {"dicom-stack", "nifti"}:
            raise HTTPException(404, "This item is not a radiology image")
        with closing(connect()) as db:
            version = db.execute("SELECT metadata_json FROM image_versions WHERE slide_id = ? ORDER BY version DESC", (slide_id,)).fetchone()
        metadata = json.loads(version["metadata_json"]) if version and version.get("metadata_json") else {}
        return slide, metadata

    @router.get("/api/slides/{slide_id}/radiology", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def radiology_metadata(slide_id: int, current_user: dict = Depends(get_current_user)):
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        plane_counts = None
        if slide["file_type"] == "nifti":
            source = path if path.is_file() else next(path.parent.glob("*.nii*"))
            plane_counts = nifti_plane_counts(source)
        return {
            "id": slide["id"],
            "file_type": slide["file_type"],
            "format": slide["format"],
            "modality": metadata.get("modality"),
            "instance_count": slide["level_count"],
            "plane_counts": plane_counts,
            "width": slide["width"],
            "height": slide["height"],
            "spacing_available": bool((metadata.get("physical_calibration") or {}).get("available")),
            "renderer_type": metadata.get("renderer_type") or slide["file_type"],
            "calibration": nifti_calibration(metadata) if slide["file_type"] == "nifti" else (
                {"modality": "CT", "intensity_unit": "HU", "calibration_status": "verified", "calibration_source": "dicom", "hu_threshold_supported": True}
                if "CT" in str(metadata.get("modality") or slide["format"] or "").upper() else
                {"modality": metadata.get("modality"), "intensity_unit": "native", "calibration_status": "not_applicable", "calibration_source": None, "hu_threshold_supported": False}
            ),
            "volume_supported": slide["file_type"] == "nifti" or int(slide["level_count"] or 0) >= 8,
        }

    @router.get("/api/slides/{slide_id}/radiology/frame", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def radiology_frame(slide_id: int, index: int = Query(0, ge=0), plane: str = Query("axial"), center: float | None = None, width: float | None = None, min_value: float | None = None, max_value: float | None = None, display_center: float | None = None, display_width: float | None = None, current_user: dict = Depends(get_current_user)):
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        try:
            if slide["file_type"] == "nifti":
                payload, _count = render_nifti_slice(path if path.is_file() else next(path.parent.glob("*.nii*")), plane, index, center, width, min_value, max_value, display_center, display_width)
            else:
                ordered = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
                instances = ordered or sorted(item for item in path.parent.iterdir() if item.is_file())
                if index >= len(instances):
                    raise HTTPException(400, "Slice index is outside this series")
                payload = render_dicom_frame(instances[index], center, width, min_value, max_value, display_center, display_width)
        except ImageValidationError as exc:
            raise HTTPException(400, str(exc)) from exc
        return Response(payload, media_type="image/png")

    @router.get("/api/slides/{slide_id}/radiology/vessel-preview", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def vessel_preview(
        slide_id: int,
        index: int = Query(0, ge=0),
        plane: str = Query("axial"),
        preset: str = Query("all"),
        sigma_min: float = Query(1.0, gt=0, le=20),
        sigma_max: float = Query(5.0, gt=0, le=20),
        sigma_step: float = Query(1.0, gt=0, le=10),
        alpha: float = Query(0.5, gt=0, le=5),
        beta: float = Query(0.5, gt=0, le=5),
        bright: bool = Query(True),
        current_user: dict = Depends(get_current_user),
    ):
        """Frangi vesselness of the current slice. The source scan is not modified."""
        import pydicom
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        try:
            scales = sigma_range(preset, sigma_min, sigma_max, sigma_step)
            if slide["file_type"] == "nifti":
                source = path if path.is_file() else next(path.parent.glob("*.nii*"))
                values, _count = _nifti_display_values(source, plane, index)
            else:
                ordered = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
                instances = ordered or sorted(item for item in path.parent.iterdir() if item.is_file())
                if index >= len(instances):
                    raise HTTPException(400, "Slice index is outside this series")
                dataset = pydicom.dcmread(str(instances[index]), force=True)
                try:
                    values = calibrated_ct_pixels(dataset)
                except ImageValidationError:
                    values = dicom_intensity_pixels(dataset)
            response = frangi_2d(values, scales, alpha=alpha, beta=beta, bright=bright)
            if float(response.max()) <= 0:
                raise HTTPException(422, "No tubular response was found for these settings")
            from app.services.radiology.radiology_frames import _png
            return Response(_png((response * 255).astype("uint8")), media_type="image/png", headers={"X-Vessel-Scales": ",".join(str(item) for item in scales)})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ImageValidationError as exc:
            raise HTTPException(400, str(exc)) from exc

    def _load_volume_for_vessel(slide, metadata, path, preset, sigma_min, sigma_max, sigma_step, alpha, beta, bright):
        import numpy as np
        if slide["file_type"] == "nifti":
            payload, info = nifti_volume_bytes(path if path.is_file() else next(path.parent.glob("*.nii*")), "preview")
        else:
            ordered = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
            instances = ordered or sorted(item for item in path.parent.iterdir() if item.is_file())
            payload, info = dicom_volume_bytes(instances, "preview")
        values = np.frombuffer(payload, dtype=np.float32).reshape(info["dimensions"], order="F").copy()
        return values, info["spacing"], {
            "sigmas": sigma_range(preset, sigma_min, sigma_max, sigma_step),
            "alpha": alpha, "beta": beta, "bright": bright, "preview": info.get("preview"),
        }

    @router.post("/api/slides/{slide_id}/radiology/vessel-volume", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def start_vessel_volume(
        slide_id: int,
        preset: str = Query("all"),
        sigma_min: float = Query(1.0, gt=0, le=20),
        sigma_max: float = Query(5.0, gt=0, le=20),
        sigma_step: float = Query(1.0, gt=0, le=10),
        alpha: float = Query(0.5, gt=0, le=5),
        beta: float = Query(0.5, gt=0, le=5),
        bright: bool = Query(True),
        current_user: dict = Depends(get_current_user),
    ):
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        try:
            job = start_volume_job(
                lambda: _load_volume_for_vessel(slide, metadata, path, preset, sigma_min, sigma_max, sigma_step, alpha, beta, bright),
                f"{slide_id}|{preset}|{bright}|{sigma_min}|{sigma_max}|{sigma_step}|{alpha}|{beta}",
            )
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return job

    @router.get("/api/slides/{slide_id}/radiology/vessel-volume/{job_id}", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def vessel_volume_status(slide_id: int, job_id: str, current_user: dict = Depends(get_current_user)):
        _radiology_record(slide_id, current_user)
        status = job_status(job_id)
        if not status:
            raise HTTPException(404, "Vessel job not found")
        return status

    @router.post("/api/slides/{slide_id}/radiology/vessel-volume/{job_id}/cancel", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def vessel_volume_cancel(slide_id: int, job_id: str, current_user: dict = Depends(get_current_user)):
        _radiology_record(slide_id, current_user)
        if not cancel_job(job_id):
            raise HTTPException(404, "Vessel job not found")
        return {"job_id": job_id, "status": "cancelling"}

    @router.get("/api/slides/{slide_id}/radiology/vessel-volume/{job_id}/data", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def vessel_volume_data(slide_id: int, job_id: str, current_user: dict = Depends(get_current_user)):
        _radiology_record(slide_id, current_user)
        found = job_volume(job_id)
        if not found:
            raise HTTPException(404, "Vessel volume is not ready")
        volume, info = found
        dimensions = info["dimensions"]
        spacing = info["spacing"]
        headers = {
            "X-Dim-I": str(dimensions[0]), "X-Dim-J": str(dimensions[1]), "X-Dim-K": str(dimensions[2]),
            "X-Spacing-I": str(spacing[0]), "X-Spacing-J": str(spacing[1]), "X-Spacing-K": str(spacing[2]),
            "X-Dtype": "float32", "X-Value-Min": "0", "X-Value-Max": str(info.get("value_max") or 1),
            "X-Vessel-Mean": str(info.get("vessel_mean") or 0),
            "X-Vessel-P99": str(info.get("p99") or 0),
            "X-Vessel-Nonzero": str(info.get("nonzero_fraction") or 0),
            "X-Intensity-Unit": "vesselness", "X-Preview": "1" if info.get("preview") else "0",
        }
        return Response(volume.tobytes(order="F"), media_type="application/octet-stream", headers=headers)

    @router.get("/api/slides/{slide_id}/radiology/vessel-volume/{job_id}/export", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def vessel_volume_export(slide_id: int, job_id: str, current_user: dict = Depends(get_current_user)):
        _radiology_record(slide_id, current_user)
        found = job_volume(job_id)
        if not found:
            raise HTTPException(404, "Vessel volume is not ready")
        volume, info = found
        import io
        import nibabel as nib
        import numpy as np
        spacing = info["spacing"]
        affine = np.diag([float(spacing[0]), float(spacing[1]), float(spacing[2]), 1.0])
        image = nib.Nifti1Image(np.asarray(volume, dtype=np.float32), affine)
        image.header["descrip"] = b"Vista Frangi vesselness (derived)"
        buffer = io.BytesIO()
        nib.save(image, buffer)
        return Response(buffer.getvalue(), media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="vesselness-{job_id}.nii"'})

    @router.get("/api/slides/{slide_id}/radiology/hu-mask", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def radiology_hu_mask(slide_id: int, index: int = Query(0, ge=0), min_hu: float = Query(...), max_hu: float = Query(...), color: str = Query("red"), scale: str = Query("hu"), plane: str = Query("axial"), current_user: dict = Depends(get_current_user)):
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        try:
            if slide["file_type"] == "nifti":
                source = path if path.is_file() else next(path.parent.glob("*.nii*"))
                calibration = nifti_calibration(metadata)
                if scale == "hu" and not calibration["hu_threshold_supported"]:
                    raise ImageValidationError("HU thresholding requires verified CT calibration. This NIfTI intensity scale is not verified as Hounsfield units.")
                payload, stats = nifti_threshold_png(source, plane, index, min_hu, max_hu, color)
                unit = "HU" if scale == "hu" else "native"
            else:
                modality = str(metadata.get("modality") or slide["format"] or "").upper()
                is_ct = "CT" in modality
                if scale == "hu" and not is_ct:
                    raise ImageValidationError("HU thresholding requires a calibrated CT image")
                ordered = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
                instances = ordered or sorted(item for item in (path.parent.iterdir() if path.parent.is_dir() else []) if item.is_file())
                if instances and index >= len(instances):
                    raise HTTPException(400, "Slice index is outside this series")
                instance = instances[index] if instances else path
                if not Path(instance).is_file():
                    raise HTTPException(400, "The imaging source file for this slice is missing")
                # Prefer strict HU for CT when requested; otherwise modality intensities.
                if is_ct and scale == "hu":
                    try:
                        payload, stats = hu_mask_png(instance, min_hu, max_hu, color)
                        unit = "HU"
                    except ImageValidationError:
                        payload, stats = dicom_intensity_mask_png(instance, min_hu, max_hu, color)
                        unit = "intensity"
                else:
                    payload, stats = dicom_intensity_mask_png(instance, min_hu, max_hu, color)
                    unit = "HU" if is_ct else "intensity"
        except HTTPException:
            raise
        except ImageValidationError as exc:
            raise HTTPException(400, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(400, "The CT source file for this slice is missing") from exc
        headers = {
            "X-Matching-Pixels": str(stats["matching_pixels"]),
            "X-Eligible-Pixels": str(stats["eligible_pixels"]),
            "X-Percentage": str(stats["percentage"]),
            "X-Width": str(stats["width"]),
            "X-Height": str(stats["height"]),
            "X-Unit": unit,
            "Cache-Control": "private, max-age=300",
        }
        if stats.get("value_min") is not None:
            headers["X-Value-Min"] = str(stats["value_min"])
        if stats.get("value_max") is not None:
            headers["X-Value-Max"] = str(stats["value_max"])
        return Response(payload, media_type="image/png", headers=headers)

    @router.get("/api/slides/{slide_id}/radiology/volume", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def radiology_volume(slide_id: int, quality: str = Query("preview"), current_user: dict = Depends(get_current_user)):
        slide, metadata = _radiology_record(slide_id, current_user)
        path = stored_path_fn(slide["filename"])
        try:
            if slide["file_type"] == "nifti":
                payload, info = nifti_volume_bytes(path if path.is_file() else next(path.parent.glob("*.nii*")), quality)
            else:
                ordered = [Path(item["path"]) for item in metadata.get("instances") or [] if item.get("path")]
                instances = ordered or sorted(item for item in path.parent.iterdir() if item.is_file())
                payload, info = dicom_volume_bytes(instances, quality)
        except ImageValidationError as exc:
            raise HTTPException(400, str(exc)) from exc
        dimensions = info["dimensions"]
        spacing = info["spacing"]
        headers = {
            "X-Dim-I": str(dimensions[0]),
            "X-Dim-J": str(dimensions[1]),
            "X-Dim-K": str(dimensions[2]),
            "X-Spacing-I": str(spacing[0]),
            "X-Spacing-J": str(spacing[1]),
            "X-Spacing-K": str(spacing[2]),
            "X-Preview": "1" if info["preview"] else "0",
            "X-Quality": str(info.get("quality") or quality),
            "X-Order": info["order"],
            "X-Dtype": str(info.get("dtype") or "float32"),
            "Cache-Control": "private, max-age=300",
        }
        if info.get("value_min") is not None:
            headers["X-Value-Min"] = str(info["value_min"])
        if info.get("value_max") is not None:
            headers["X-Value-Max"] = str(info["value_max"])
        if info.get("intensity_unit"):
            headers["X-Intensity-Unit"] = str(info["intensity_unit"])
        return Response(payload, media_type="application/octet-stream", headers=headers)

    @router.get("/api/slides/{slide_id}/image", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_image(slide_id: int, current_user: dict = Depends(get_current_user)):
        slide = get_slide_fn(slide_id)
        require_assigned_case_fn(get_case_fn(slide["case_id"]), current_user)
        return raster_response(slide)

    @router.get("/api/slides/{slide_id}/thumbnail", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_thumbnail(slide_id: int, current_user: dict = Depends(get_current_user)):
        row = get_slide_fn(slide_id)
        require_assigned_case_fn(get_case_fn(row["case_id"]), current_user)
        if row["file_type"] == "raster":
            return raster_response(row)
        if row["file_type"] in {"dicom-stack", "nifti"}:
            path = stored_path_fn(row["filename"])
            try:
                if row["file_type"] == "nifti":
                    payload = nifti_thumbnail_jpeg(path if path.is_file() else next(path.parent.glob("*.nii*")))
                else:
                    instance = path if path.is_file() else next(item for item in path.parent.iterdir() if item.is_file())
                    payload = dicom_thumbnail_jpeg(instance)
            except (ImageValidationError, OSError, StopIteration) as exc:
                raise HTTPException(400, str(exc) or "Thumbnail could not be created") from exc
            return Response(payload, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
        _, path = require_wsi_slide(slide_id)
        with slide_cache.acquire(path) as slide:
            thumbnail = slide.get_thumbnail((512, 512)).convert("RGB")
            output = BytesIO()
            thumbnail.save(output, "JPEG", quality=82)
        return Response(output.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @router.get("/api/slides/{slide_id}/slide", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_metadata(slide_id: int, current_user: dict = Depends(get_current_user)):
        row, path = require_wsi_slide(slide_id)
        require_assigned_case_fn(get_case_fn(row["case_id"]), current_user)
        with slide_cache.acquire(path) as slide:
            deep_zoom = DeepZoomGenerator(slide, tile_size=TILE_SIZE, overlap=TILE_OVERLAP)
            return {
                "id": row["id"],
                "format": row["format"],
                "width": row["width"],
                "height": row["height"],
                "level_count": deep_zoom.level_count,
                "tile_size": TILE_SIZE,
                "overlap": TILE_OVERLAP,
                "dzi_url": f"/api/slides/{slide_id}/slide.dzi",
            }

    @router.get("/api/slides/{slide_id}/slide.dzi", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_descriptor(slide_id: int, current_user: dict = Depends(get_current_user)):
        row, path = require_wsi_slide(slide_id)
        require_assigned_case_fn(get_case_fn(row["case_id"]), current_user)
        with slide_cache.acquire(path) as slide:
            descriptor = DeepZoomGenerator(slide, tile_size=TILE_SIZE, overlap=TILE_OVERLAP).get_dzi("jpeg")
        return Response(descriptor, media_type="application/xml", headers={"Cache-Control": "private, max-age=3600"})

    @router.get("/api/slides/{slide_id}/slide_files/{level}/{column}_{row}.jpeg", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def slide_tile(slide_id: int, level: int, column: int, row: int, current_user: dict = Depends(get_current_user)):
        slide = get_slide_fn(slide_id)
        require_assigned_case_fn(get_case_fn(slide["case_id"]), current_user)
        if min(level, column, row) < 0:
            raise HTTPException(404, "Tile not found")

        cached_tile = get_cached_tile(slide_id, level, column, row)
        if cached_tile is not None:
            return Response(cached_tile, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

        _, path = get_cached_wsi(slide_id)
        try:
            with slide_cache.acquire_generator(path) as deep_zoom:
                if level >= deep_zoom.level_count:
                    raise HTTPException(404, "Tile not found")
                tiles_x, tiles_y = deep_zoom.level_tiles[level]
                if column >= tiles_x or row >= tiles_y:
                    raise HTTPException(404, "Tile not found")
                tile = deep_zoom.get_tile(level, (column, row)).convert("RGB")

            output = BytesIO()
            tile.save(output, "JPEG", quality=85)
            jpeg_data = output.getvalue()
            set_cached_tile(slide_id, level, column, row, jpeg_data)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(500, f"Could not render slide tile: {exc}") from exc
        return Response(jpeg_data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    # --- Legacy Case-Level Resolution Aliases ---

    @router.get("/api/cases/{case_pk}/image", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def legacy_image(case_pk: int, current_user: dict = Depends(get_current_user)):
        slide = first_slide(case_pk)
        require_assigned_case_fn(get_case_fn(case_pk), current_user)
        return raster_response(slide)

    @router.get("/api/cases/{case_pk}/thumbnail", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def legacy_thumbnail(case_pk: int, current_user: dict = Depends(get_current_user)):
        return slide_thumbnail(first_slide(case_pk)["id"], current_user=current_user)

    @router.get("/api/cases/{case_pk}/slide", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def legacy_metadata(case_pk: int, current_user: dict = Depends(get_current_user)):
        return slide_metadata(first_slide(case_pk)["id"], current_user=current_user)

    @router.get("/api/cases/{case_pk}/slide.dzi", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def legacy_descriptor(case_pk: int, current_user: dict = Depends(get_current_user)):
        return slide_descriptor(first_slide(case_pk)["id"], current_user=current_user)

    @router.get("/api/cases/{case_pk}/slide_files/{level}/{column}_{row}.jpeg", dependencies=[Depends(require_roles(CLINICAL_READ_ROLES))])
    def legacy_tile(case_pk: int, level: int, column: int, row: int, current_user: dict = Depends(get_current_user)):
        return slide_tile(first_slide(case_pk)["id"], level, column, row, current_user=current_user)

    return router
