"""Chest X-ray scores from the project-local TorchXRayVision checkpoint.

The model runs in TORCHXRAY_PYTHON so VISTA's own packages stay unchanged.
One worker process loads the weights once.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path

FEATURE_CODE = "XRAY_CHEST_ANALYSIS"
MODEL_NAME = "TorchXRayVision DenseNet-121"
WEIGHTS = "densenet121-res224-all"
LABELS = [
    "Atelectasis", "Consolidation", "Infiltration", "Pneumothorax", "Edema",
    "Emphysema", "Fibrosis", "Effusion", "Pneumonia", "Pleural_Thickening",
    "Cardiomegaly", "Nodule", "Mass", "Hernia", "Lung Lesion", "Fracture",
    "Lung Opacity", "Enlarged Cardiomediastinum",
]
ACCEPTED_MODALITIES = {"CR", "DX"}
ACCEPTED_SYNTAX = {"1.2.840.10008.1.2", "1.2.840.10008.1.2.1"}

_LOCK = threading.Lock()
_PROCESS = None


class XrayError(ValueError):
    def __init__(self, message, category="invalid_image"):
        super().__init__(message)
        self.category = category


def project_root():
    return Path(__file__).resolve().parents[4]  # repo root


def weights_file():
    return project_root() / "Ai models" / "xrayvision" / "models" / (
        "nih-pc-chex-mimic_ch-google-openi-kaggle-densenet121-d121-tw-lr001-rot45-tr15-sc15-seed0-best.pt"
    )


def worker_script():
    return project_root() / "Ai models" / "xrayvision" / "worker.py"


def _env(name, default=""):
    value = os.environ.get(name)
    if value:
        return value
    env_file = Path(__file__).resolve().parents[3] / ".env"  # backend/.env
    if not env_file.is_file():
        return default
    prefix = name + "="
    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    return default


def python_executable():
    return _env("TORCHXRAY_PYTHON").strip()


def validate_dicom_dataset(dataset):
    modality = str(getattr(dataset, "Modality", "") or "").strip().upper()
    if modality not in ACCEPTED_MODALITIES:
        raise XrayError(
            f"Unsupported DICOM modality '{modality or 'missing'}'. Only CR and DX chest radiographs are accepted.",
            "unsupported_modality",
        )
    frames = int(getattr(dataset, "NumberOfFrames", 1) or 1)
    if frames != 1:
        raise XrayError("Only a single-frame chest radiograph is accepted.", "unsupported_dicom")
    photometric = str(getattr(dataset, "PhotometricInterpretation", "") or "").strip().upper()
    samples = int(getattr(dataset, "SamplesPerPixel", 1) or 1)
    if photometric != "MONOCHROME2" or samples != 1:
        raise XrayError(
            "Only single-channel MONOCHROME2 is accepted. MONOCHROME1 and RGB DICOM are not enabled.",
            "unsupported_dicom",
        )
    syntax = ""
    if getattr(dataset, "file_meta", None) is not None:
        syntax = str(getattr(dataset.file_meta, "TransferSyntaxUID", "") or "")
    if syntax not in ACCEPTED_SYNTAX:
        raise XrayError(
            "Only uncompressed Implicit or Explicit VR Little Endian DICOM is accepted.",
            "unsupported_dicom",
        )
    if not hasattr(dataset, "BitsStored"):
        raise XrayError("DICOM file is missing BitsStored.", "invalid_image")
    return {"modality": modality, "photometric": photometric, "transfer_syntax": syntax}


def _stop_process():
    global _PROCESS
    process = _PROCESS
    _PROCESS = None
    if process is None:
        return
    try:
        process.kill()
    except OSError:
        pass


def _ensure_worker():
    global _PROCESS
    if _PROCESS is not None and _PROCESS.poll() is None:
        return _PROCESS
    executable = python_executable()
    if not executable or not Path(executable).is_file():
        raise XrayError("TorchXRayVision Python is not configured", "not_configured")
    if not weights_file().is_file():
        raise XrayError("The chest X-ray checkpoint is not installed", "missing_weights")
    process = subprocess.Popen(
        [executable, str(worker_script())],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    ready = process.stdout.readline()
    if not ready:
        err = process.stderr.read() if process.stderr else ""
        process.kill()
        raise XrayError(f"The chest X-ray worker did not start. {err[-300:]}", "inference_failed")
    payload = json.loads(ready)
    if not payload.get("ready") or payload.get("labels") != LABELS:
        process.kill()
        raise XrayError("The chest X-ray worker returned an unexpected label set", "inference_failed")
    _PROCESS = process
    return process


def predict_path(path: Path):
    path = Path(path)
    if not path.is_file():
        raise XrayError("The image file is missing", "missing_image")
    suffix = path.suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".dcm", ".dicom"} and not _looks_dicom(path):
        raise XrayError("Chest X-ray analysis accepts PNG, JPG, or CR/DX DICOM", "invalid_image")
    with _LOCK:
        process = _ensure_worker()
        process.stdin.write(json.dumps({"image": str(path)}) + "\n")
        process.stdin.flush()
        line = process.stdout.readline()
        if not line:
            _stop_process()
            raise XrayError("The chest X-ray worker stopped during inference", "inference_failed")
        payload = json.loads(line)
    if not payload.get("ok"):
        message = payload.get("error") or "Chest X-ray analysis failed"
        category = "unsupported_modality" if "modality" in message.lower() else "invalid_image"
        raise XrayError(message, category)
    payload["model_version"] = WEIGHTS
    return payload


def _looks_dicom(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            header = handle.read(132)
    except OSError:
        return False
    return len(header) >= 132 and header[128:132] == b"DICM"


def init_xray_catalog(connect_fn):
    from contextlib import closing
    with closing(connect_fn()) as db:
        db.execute(
            """IF NOT EXISTS (SELECT 1 FROM ai_features WHERE feature_code = ?)
            INSERT INTO ai_features (
                feature_code, feature_name, description, is_implemented, is_active,
                is_catalog_visible, catalog_category, catalog_summary, catalog_purpose,
                catalog_value, catalog_title, catalog_display_order, catalog_outputs_json
            ) VALUES (
                ?, 'TorchXRayVision DenseNet-121',
                'Research-only 18-score chest X-ray analysis.',
                1, 1, 1,
                'Radiology',
                'Scores one chest radiograph with densenet121-res224-all.',
                'PNG, JPG, and uncompressed CR/DX MONOCHROME2.',
                'Scores are model outputs, not a diagnosis.',
                'TorchXRayVision DenseNet-121',
                7,
                ?
            )""",
            (FEATURE_CODE, FEATURE_CODE, '["18 scores","Research use only"]'),
        )
        db.commit()
