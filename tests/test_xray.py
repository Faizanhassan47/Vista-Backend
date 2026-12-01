import numpy as np
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from services.xray_engine import LABELS, XrayError, validate_dicom_dataset, weights_file


def _dataset(**fields):
    class Meta:
        TransferSyntaxUID = fields.get("syntax", "1.2.840.10008.1.2.1")

    class Dataset:
        file_meta = Meta()
        Modality = fields.get("modality", "CR")
        NumberOfFrames = fields.get("frames", 1)
        PhotometricInterpretation = fields.get("photometric", "MONOCHROME2")
        SamplesPerPixel = fields.get("samples", 1)
        BitsStored = fields.get("bits", 12)

    return Dataset()


def test_cr_monochrome2_is_accepted_and_others_are_rejected():
    assert validate_dicom_dataset(_dataset())["modality"] == "CR"
    assert validate_dicom_dataset(_dataset(modality="DX"))["modality"] == "DX"
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(modality="CT"))
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(modality="MR"))
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(photometric="MONOCHROME1"))
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(photometric="RGB", samples=3))
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(frames=8))
    with pytest.raises(XrayError):
        validate_dicom_dataset(_dataset(syntax="1.2.840.10008.1.2.4.50"))


def test_checkpoint_is_inside_the_project():
    path = weights_file()
    assert path.name.endswith(".pt")
    assert "xrayvision" in path.parts
    assert path.is_file()
    assert len(LABELS) == 18


def test_predict_requires_authentication():
    from routes.xray_api import create_xray_router

    def reject(_roles):
        def dependency(user=Depends(lambda: None)):
            if user is None:
                raise HTTPException(401, "Authentication required")
            return user
        return dependency

    app = FastAPI()
    app.include_router(create_xray_router(
        connect_func=None,
        require_roles_func=reject,
        get_current_user_func=lambda: None,
        get_slide_func=lambda _slide_id: {"id": 1, "case_id": 1, "file_type": "raster", "filename": "x.png"},
        get_case_func=lambda _case_id: {"id": 1},
        stored_path_func=lambda name: name,
        require_assigned_case_func=lambda _case, _user: None,
        audit_func=None,
    ))
    assert TestClient(app).post("/api/ai/xray/predict", json={"slide_id": 1}).status_code == 401


def test_png_inference_returns_eighteen_scores():
    pytest.importorskip("torch")
    from services.xray_engine import predict_path
    image = next((
        path for path in (
            __import__("pathlib").Path(r"E:\TorchXRayVision-AI\test-data\chest_xray.png"),
        ) if path.is_file()
    ), None)
    if image is None or not __import__("pathlib").Path(r"E:\TorchXRayVision-AI\.venv\Scripts\python.exe").is_file():
        pytest.skip("Validated X-ray sample or Python environment is not present")
    import os
    os.environ["TORCHXRAY_PYTHON"] = r"E:\TorchXRayVision-AI\.venv\Scripts\python.exe"
    result = predict_path(image)
    assert list(result["scores"]) == LABELS
    assert len(result["scores"]) == 18
    assert np.isfinite(list(result["scores"].values())).all()
    assert "diagnosis" not in result["disclaimer"].lower() or "not a diagnosis" in result["disclaimer"].lower()
