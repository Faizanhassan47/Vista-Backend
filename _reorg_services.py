"""One-shot reorganizer for app/services into domain folders."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_SERVICES = ROOT / "app" / "services"
LEGACY_SERVICES = ROOT / "services"

# module_filename or dirname -> destination package folder under app/services
MOVES: dict[str, str] = {
    # ai_report
    "ai_report_draft.py": "ai_report",
    "report_service.py": "ai_report",
    "report_intelligence": "ai_report",
    # ai
    "ai_engine.py": "ai",
    "ai_evidence_service.py": "ai",
    "ai_case_intelligence.py": "ai",
    "ai_licensing_service.py": "ai",
    "ai_subscription_service.py": "ai",
    "camelyon_engine.py": "ai",
    "kongnet_engine.py": "ai",
    "grandqc_engine.py": "ai",
    "grandqc_repository.py": "ai",
    "ai_fusion": "ai",
    # radiology
    "neuromri_engine.py": "radiology",
    "neuromri_gradcam.py": "radiology",
    "neuromri_preprocessing.py": "radiology",
    "xray_engine.py": "radiology",
    "totalsegmentator_service.py": "radiology",
    "totalsegmentator_jobs.py": "radiology",
    "totalsegmentator_catalog.json": "radiology",
    "radiology_frames.py": "radiology",
    "radiology_service.py": "radiology",
    "vessel_enhancement.py": "radiology",
    "dicom_reader.py": "radiology",
    "dicom_wsi_sample.py": "radiology",
    "dicomweb_client.py": "radiology",
    "nrrd_reader.py": "radiology",
    # patient
    "export.py": "patient",
    "patient_test_link.py": "patient",
    # hl7
    "hl7_apply.py": "hl7",
    "hl7_engine.py": "hl7",
    "hl7_mllp.py": "hl7",
    # imaging
    "slide_cache.py": "imaging",
    "slide_identity.py": "imaging",
    "slide_patches.py": "imaging",
    "image_qc.py": "imaging",
    "image_validation.py": "imaging",
    "scanner_adapters.py": "imaging",
    "dip_service.py": "imaging",
    "registration_service.py": "imaging",
    "barcode_label.py": "imaging",
    "pathology_service.py": "imaging",
    # platform
    "object_storage.py": "platform",
    "job_queue.py": "platform",
    "job_queue_worker.py": "platform",
    "payment_provider.py": "platform",
    "auth_service.py": "platform",
    "api.py": "platform",
}

# old import prefix -> new import prefix (longest first later)
IMPORT_REWRITES: list[tuple[str, str]] = [
    ("app.services.report_intelligence", "app.services.ai_report.report_intelligence"),
    ("app.services.ai_fusion", "app.services.ai.ai_fusion"),
    ("app.services.ai_report_draft", "app.services.ai_report.ai_report_draft"),
    ("app.services.report_service", "app.services.ai_report.report_service"),
    ("app.services.ai_engine", "app.services.ai.ai_engine"),
    ("app.services.ai_evidence_service", "app.services.ai.ai_evidence_service"),
    ("app.services.ai_case_intelligence", "app.services.ai.ai_case_intelligence"),
    ("app.services.ai_licensing_service", "app.services.ai.ai_licensing_service"),
    ("app.services.ai_subscription_service", "app.services.ai.ai_subscription_service"),
    ("app.services.camelyon_engine", "app.services.ai.camelyon_engine"),
    ("app.services.kongnet_engine", "app.services.ai.kongnet_engine"),
    ("app.services.grandqc_engine", "app.services.ai.grandqc_engine"),
    ("app.services.grandqc_repository", "app.services.ai.grandqc_repository"),
    ("app.services.neuromri_engine", "app.services.radiology.neuromri_engine"),
    ("app.services.neuromri_gradcam", "app.services.radiology.neuromri_gradcam"),
    ("app.services.neuromri_preprocessing", "app.services.radiology.neuromri_preprocessing"),
    ("app.services.xray_engine", "app.services.radiology.xray_engine"),
    ("app.services.totalsegmentator_service", "app.services.radiology.totalsegmentator_service"),
    ("app.services.totalsegmentator_jobs", "app.services.radiology.totalsegmentator_jobs"),
    ("app.services.radiology_frames", "app.services.radiology.radiology_frames"),
    ("app.services.radiology_service", "app.services.radiology.radiology_service"),
    ("app.services.vessel_enhancement", "app.services.radiology.vessel_enhancement"),
    ("app.services.dicom_reader", "app.services.radiology.dicom_reader"),
    ("app.services.dicom_wsi_sample", "app.services.radiology.dicom_wsi_sample"),
    ("app.services.dicomweb_client", "app.services.radiology.dicomweb_client"),
    ("app.services.nrrd_reader", "app.services.radiology.nrrd_reader"),
    ("app.services.export", "app.services.patient.export"),
    ("app.services.patient_test_link", "app.services.patient.patient_test_link"),
    ("app.services.hl7_apply", "app.services.hl7.hl7_apply"),
    ("app.services.hl7_engine", "app.services.hl7.hl7_engine"),
    ("app.services.hl7_mllp", "app.services.hl7.hl7_mllp"),
    ("app.services.slide_cache", "app.services.imaging.slide_cache"),
    ("app.services.slide_identity", "app.services.imaging.slide_identity"),
    ("app.services.slide_patches", "app.services.imaging.slide_patches"),
    ("app.services.image_qc", "app.services.imaging.image_qc"),
    ("app.services.image_validation", "app.services.imaging.image_validation"),
    ("app.services.scanner_adapters", "app.services.imaging.scanner_adapters"),
    ("app.services.dip_service", "app.services.imaging.dip_service"),
    ("app.services.registration_service", "app.services.imaging.registration_service"),
    ("app.services.barcode_label", "app.services.imaging.barcode_label"),
    ("app.services.pathology_service", "app.services.imaging.pathology_service"),
    ("app.services.object_storage", "app.services.platform.object_storage"),
    ("app.services.job_queue_worker", "app.services.platform.job_queue_worker"),
    ("app.services.job_queue", "app.services.platform.job_queue"),
    ("app.services.payment_provider", "app.services.platform.payment_provider"),
    ("app.services.auth_service", "app.services.platform.auth_service"),
    ("app.services.api", "app.services.platform.api"),
    # legacy services.* imports used in older route copies
    ("services.report_intelligence", "app.services.ai_report.report_intelligence"),
    ("services.ai_fusion", "app.services.ai.ai_fusion"),
    ("services.ai_engine", "app.services.ai.ai_engine"),
    ("services.kongnet_engine", "app.services.ai.kongnet_engine"),
    ("services.grandqc_engine", "app.services.ai.grandqc_engine"),
    ("services.grandqc_repository", "app.services.ai.grandqc_repository"),
    ("services.camelyon_engine", "app.services.ai.camelyon_engine"),
    ("services.ai_evidence_service", "app.services.ai.ai_evidence_service"),
    ("services.ai_case_intelligence", "app.services.ai.ai_case_intelligence"),
    ("services.ai_licensing_service", "app.services.ai.ai_licensing_service"),
    ("services.ai_subscription_service", "app.services.ai.ai_subscription_service"),
    ("services.neuromri_engine", "app.services.radiology.neuromri_engine"),
    ("services.neuromri_gradcam", "app.services.radiology.neuromri_gradcam"),
    ("services.neuromri_preprocessing", "app.services.radiology.neuromri_preprocessing"),
    ("services.xray_engine", "app.services.radiology.xray_engine"),
    ("services.totalsegmentator_service", "app.services.radiology.totalsegmentator_service"),
    ("services.totalsegmentator_jobs", "app.services.radiology.totalsegmentator_jobs"),
    ("services.radiology_frames", "app.services.radiology.radiology_frames"),
    ("services.vessel_enhancement", "app.services.radiology.vessel_enhancement"),
    ("services.dicom_reader", "app.services.radiology.dicom_reader"),
    ("services.dicom_wsi_sample", "app.services.radiology.dicom_wsi_sample"),
    ("services.dicomweb_client", "app.services.radiology.dicomweb_client"),
    ("services.nrrd_reader", "app.services.radiology.nrrd_reader"),
    ("services.export", "app.services.patient.export"),
    ("services.hl7_apply", "app.services.hl7.hl7_apply"),
    ("services.hl7_engine", "app.services.hl7.hl7_engine"),
    ("services.hl7_mllp", "app.services.hl7.hl7_mllp"),
    ("services.slide_cache", "app.services.imaging.slide_cache"),
    ("services.slide_identity", "app.services.imaging.slide_identity"),
    ("services.slide_patches", "app.services.imaging.slide_patches"),
    ("services.image_qc", "app.services.imaging.image_qc"),
    ("services.image_validation", "app.services.imaging.image_validation"),
    ("services.scanner_adapters", "app.services.imaging.scanner_adapters"),
    ("services.dip_service", "app.services.imaging.dip_service"),
    ("services.registration_service", "app.services.imaging.registration_service"),
    ("services.barcode_label", "app.services.imaging.barcode_label"),
    ("services.object_storage", "app.services.platform.object_storage"),
    ("services.job_queue_worker", "app.services.platform.job_queue_worker"),
    ("services.job_queue", "app.services.platform.job_queue"),
    ("services.payment_provider", "app.services.platform.payment_provider"),
    ("services.api", "app.services.platform.api"),
]


def ensure_package(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    init = path / "__init__.py"
    if not init.exists():
        init.write_text('"""Domain services package."""\n', encoding="utf-8")


def move_items() -> None:
    packages = sorted({dest for dest in MOVES.values()})
    for package in packages:
        ensure_package(APP_SERVICES / package)

    for name, dest in MOVES.items():
        src = APP_SERVICES / name
        target_dir = APP_SERVICES / dest
        target = target_dir / name
        if not src.exists():
            print(f"skip missing {src}")
            continue
        if target.exists():
            print(f"already moved {name}")
            continue
        print(f"move {name} -> {dest}/")
        shutil.move(str(src), str(target))


def rewrite_imports() -> None:
    # Sort by old prefix length descending so longer matches win first
    rules = sorted(IMPORT_REWRITES, key=lambda pair: len(pair[0]), reverse=True)
    roots = [ROOT / "app", ROOT / "routes", ROOT / "sql", ROOT / "services", ROOT / "src"]
    changed = 0
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if path.name == "_reorg_services.py":
                continue
            text = path.read_text(encoding="utf-8")
            original = text
            for old, new in rules:
                # from X import / import X
                text = text.replace(f"from {old} ", f"from {new} ")
                text = text.replace(f"from {old}.", f"from {new}.")
                text = text.replace(f"import {old}\n", f"import {new}\n")
                text = text.replace(f"import {old} ", f"import {new} ")
                text = text.replace(f"import {old}.", f"import {new}.")
            if text != original:
                path.write_text(text, encoding="utf-8")
                changed += 1
                print(f"updated imports: {path.relative_to(ROOT)}")
    print(f"files updated: {changed}")


def write_compat_shims() -> None:
    """Flat compatibility shims in app/services for old import paths."""
    for name, dest in MOVES.items():
        if name.endswith(".json") or "." not in name:
            # directories get package-level shim modules handled separately
            if "." not in name:
                shim = APP_SERVICES / f"{name}.py" if False else None
            continue
        if not name.endswith(".py"):
            continue
        module = name[:-3]
        shim_path = APP_SERVICES / name
        if shim_path.exists():
            # real file still there (move failed) — skip
            continue
        target = f"app.services.{dest}.{module}"
        shim_path.write_text(
            f'"""Compatibility shim — prefer ``{target}``."""\n'
            f"from {target} import *  # noqa: F403\n",
            encoding="utf-8",
        )
        print(f"shim {name}")

    # Package shims for moved directories still imported as app.services.report_intelligence
    for pkg, dest in (("report_intelligence", "ai_report"), ("ai_fusion", "ai")):
        shim = APP_SERVICES / pkg
        if shim.exists() and shim.is_dir():
            continue
        ensure_package(shim)
        (shim / "__init__.py").write_text(
            f'"""Compatibility shim — prefer ``app.services.{dest}.{pkg}``."""\n'
            f"from app.services.{dest}.{pkg} import *  # noqa: F403\n",
            encoding="utf-8",
        )
        print(f"shim package {pkg}")


def rebuild_legacy_services_tree() -> None:
    """Organize backend/services into matching domain folders with shims."""
    # Remove old flat .py shims (keep storage)
    for path in list(LEGACY_SERVICES.iterdir()):
        if path.name in {"storage", "__pycache__"}:
            continue
        if path.is_file() and path.suffix in {".py", ".bak", ".json"}:
            path.unlink()
            print(f"removed legacy file {path.name}")
        elif path.is_dir() and path.name in {"ai_fusion", "report_intelligence", "__pycache__"}:
            shutil.rmtree(path)
            print(f"removed legacy dir {path.name}")

    packages = sorted({dest for dest in MOVES.values()})
    for package in packages:
        ensure_package(LEGACY_SERVICES / package)

    for name, dest in MOVES.items():
        if name.endswith(".json"):
            continue
        if "." not in name:
            # directory package shim
            pkg_dir = LEGACY_SERVICES / dest / name
            ensure_package(pkg_dir)
            (pkg_dir / "__init__.py").write_text(
                f'"""Compatibility shim."""\nfrom app.services.{dest}.{name} import *  # noqa: F403\n',
                encoding="utf-8",
            )
            continue
        if not name.endswith(".py"):
            continue
        module = name[:-3]
        target = f"app.services.{dest}.{module}"
        out = LEGACY_SERVICES / dest / name
        out.write_text(
            f'"""Compatibility shim — prefer ``{target}``."""\n'
            f"from {target} import *  # noqa: F403\n",
            encoding="utf-8",
        )

    # Top-level legacy flat shims so `from services.xray_engine import ...` still works
    for name, dest in MOVES.items():
        if not name.endswith(".py"):
            continue
        module = name[:-3]
        target = f"app.services.{dest}.{module}"
        out = LEGACY_SERVICES / name
        out.write_text(
            f'"""Compatibility shim — prefer ``{target}``."""\n'
            f"from {target} import *  # noqa: F403\n",
            encoding="utf-8",
        )

    for pkg, dest in (("report_intelligence", "ai_report"), ("ai_fusion", "ai")):
        ensure_package(LEGACY_SERVICES / pkg)
        (LEGACY_SERVICES / pkg / "__init__.py").write_text(
            f'"""Compatibility shim."""\nfrom app.services.{dest}.{pkg} import *  # noqa: F403\n',
            encoding="utf-8",
        )

    (LEGACY_SERVICES / "__init__.py").write_text(
        '"""Compatibility shims mirroring app.services domain packages."""\n',
        encoding="utf-8",
    )


def write_package_inits() -> None:
    inits = {
        "ai_report": (
            '"""AI-assisted report drafting and report intelligence."""\n\n'
            "from app.services.ai_report.ai_report_draft import build_ai_model_report_draft\n\n"
            '__all__ = ["build_ai_model_report_draft"]\n'
        ),
        "ai": '"""Pathology AI engines, evidence, licensing, and fusion."""\n',
        "radiology": '"""Radiology AI and volume imaging services."""\n',
        "patient": (
            '"""Patient-linked services including export and test linkage."""\n\n'
            "from app.services.patient.export import export\n\n"
            '__all__ = ["export"]\n'
        ),
        "hl7": '"""HL7 messaging and result delivery."""\n',
        "imaging": '"""Slide imaging, validation, registration, and pathology helpers."""\n',
        "platform": '"""Platform infrastructure: storage, jobs, auth, payments."""\n',
    }
    for name, content in inits.items():
        (APP_SERVICES / name / "__init__.py").write_text(content, encoding="utf-8")

    (APP_SERVICES / "__init__.py").write_text(
        '"""Domain services and business logic.\n\n'
        "Organized by package:\n"
        "- ai_report: AI draft + report intelligence\n"
        "- ai: model engines, evidence, fusion, licensing\n"
        "- radiology: NeuroMRI, X-ray, TotalSegmentator, DICOM/NIfTI\n"
        "- patient: export, patient-test linking\n"
        "- hl7: HL7 apply/engine/mllp\n"
        "- imaging: slides, QC, validation, registration\n"
        "- platform: storage, queues, auth, payments\n"
        '"""\n',
        encoding="utf-8",
    )


if __name__ == "__main__":
    move_items()
    rewrite_imports()
    write_compat_shims()
    write_package_inits()
    rebuild_legacy_services_tree()
    print("done")
