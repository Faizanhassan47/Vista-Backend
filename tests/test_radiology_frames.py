from pathlib import Path

from PIL import Image
from io import BytesIO

import numpy as np
import nibabel as nib

import pydicom
from pydicom.dataset import Dataset

from services.radiology_frames import _apply_modality_values, _downsample, _mask_png_from_values, calibrated_ct_pixels, dicom_intensity_mask_png, dicom_thumbnail_jpeg, dicom_volume_bytes, hu_mask_png, nifti_calibration, nifti_plane_counts, nifti_threshold_png, nifti_volume_bytes, render_dicom_frame, render_nifti_slice, threshold_grayscale

SAMPLE = Path(__file__).resolve().parents[1] / ".venv" / "Lib" / "site-packages" / "pydicom" / "data" / "test_files" / "693_J2KI.dcm"
CT_SMALL = Path(__file__).resolve().parents[1] / ".venv" / "Lib" / "site-packages" / "pydicom" / "data" / "test_files" / "CT_small.dcm"


def test_jpeg2000_ct_decodes_to_visible_png():
    payload = render_dicom_frame(SAMPLE, None, None)
    image = Image.open(BytesIO(payload))
    assert image.size == (512, 512)
    assert image.getextrema()[1] > 0


def test_ct_window_presets_change_the_image():
    lung = render_dicom_frame(SAMPLE, -600, 1500)
    bone = render_dicom_frame(SAMPLE, 300, 1500)
    assert lung != bone
    assert lung.startswith(b"\x89PNG")


def test_hu_mask_uses_calibrated_range():
    air, air_stats = hu_mask_png(SAMPLE, -1000, -500)
    dense, dense_stats = hu_mask_png(SAMPLE, 300, 1500)
    assert air.startswith(b"\x89PNG")
    assert 0 < air_stats["eligible_pixels"] <= 512 * 512
    assert air_stats["matching_pixels"] != dense_stats["matching_pixels"]
    assert air != dense
    assert air_stats["value_min"] is not None
    assert air_stats["value_max"] is not None


def test_dicom_intensity_mask_matches_hu_for_ct():
    air_hu, air_hu_stats = hu_mask_png(SAMPLE, -1000, -500)
    air_i, air_i_stats = dicom_intensity_mask_png(SAMPLE, -1000, -500)
    assert air_i == air_hu
    assert air_i_stats["matching_pixels"] == air_hu_stats["matching_pixels"]


def test_auto_threshold_window_keeps_selected_hu_visible():
    """Membership stays on HU. Auto display must not use the soft-tissue window."""
    import pydicom
    from services.radiology_frames import calibrated_ct_pixels
    path = Path(__file__).resolve().parents[1] / ".venv" / "Lib" / "site-packages" / "pydicom" / "data" / "test_files" / "CT_small.dcm"
    hu = calibrated_ct_pixels(pydicom.dcmread(str(path)))
    ranges = {
        "lung": (-950, -600),
        "fat": (-150, -50),
        "soft": (30, 70),
        "bone": (300, 1500),
    }
    for name, (low, high) in ranges.items():
        selected = np.isfinite(hu) & (hu >= low) & (hu <= high)
        crushed = threshold_grayscale(hu, low, high, 40, 400)
        auto = threshold_grayscale(hu, low, high, None, None)
        assert int(selected.sum()) == int((auto > 0).sum())
        if selected.any():
            assert int((auto[selected] > 0).sum()) == int(selected.sum())
            assert len(np.unique(auto[selected])) > 1 or (high - low) < 2
            if name in {"lung", "bone"}:
                assert int((crushed[selected] > 0).sum()) != int(selected.sum()) or name == "bone" and crushed[selected].min() == 255


def test_ct_hu_mapping_and_grayscale_threshold():
    dataset = Dataset()
    dataset.RescaleSlope = 1
    dataset.RescaleIntercept = -1024
    stored = np.array([[74, 424, 1024], [1324, 2024, 2025]], dtype=np.int16)
    values = _apply_modality_values(dataset, stored)
    assert values.tolist() == [[-950, -600, 0], [300, 1000, 1001]]
    display = threshold_grayscale(values, 300, 1000, 650, 2000)
    assert display[0, 0] == 0
    assert display[0, 2] == 0
    assert display[1, 2] == 0
    assert display[1, 0] > 0
    assert display[1, 1] > display[1, 0]
    assert len(set(display.ravel().tolist())) > 2


def test_rescale_is_applied_once_and_bounds_are_inclusive():
    dataset = Dataset()
    dataset.RescaleSlope = 2
    dataset.RescaleIntercept = -1024
    stored = np.array([[0, 512], [662, 100]], dtype=np.int16)
    values = _apply_modality_values(dataset, stored)
    assert values.tolist() == [[-1024, 0], [300, -824]]
    _png, stats = _mask_png_from_values(values, -1024, 0, "red")
    assert stats["matching_pixels"] == 3
    _png, above = _mask_png_from_values(values, 300, 300, "red")
    assert above["matching_pixels"] == 1


def test_nifti_volume_applies_slope_once(tmp_path):
    raw = np.zeros((2, 2, 2), dtype=np.int16)
    raw[0, 0, 0] = 10
    image = nib.Nifti1Image(raw, np.eye(4))
    image.header.set_slope_inter(2, -5)
    path = tmp_path / "scaled.nii"
    nib.save(image, path)
    payload, info = nifti_volume_bytes(path, quality="high")
    values = np.frombuffer(payload, dtype=np.float32).reshape(info["dimensions"], order="F")
    assert values[0, 0, 0] == np.float32(15)
    assert info["preview"] is False


def test_nifti_hu_is_not_inferred_from_intensities():
    assert nifti_calibration({})["hu_threshold_supported"] is False
    assert nifti_calibration({"modality": "MR"})["calibration_status"] == "not_applicable"
    verified = nifti_calibration({"modality": "CT", "intensity_unit": "HU", "calibration_source": "dicom_conversion_metadata"})
    assert verified["hu_threshold_supported"] is True
    assert nifti_calibration({"modality": "CT", "intensity_unit": "HU"})["calibration_status"] == "unverified"


def test_nifti_planes_use_voxel_spacing(tmp_path):
    volume = np.zeros((4, 6, 8), dtype=np.float32)
    image = nib.Nifti1Image(volume, np.diag([1.0, 2.0, 4.0, 1.0]))
    path = tmp_path / "spacing.nii"
    nib.save(image, path)
    assert nifti_plane_counts(path) == {"axial": 8, "coronal": 6, "sagittal": 4}
    coronal = Image.open(BytesIO(render_nifti_slice(path, "coronal", 3, None, None)[0]))
    sagittal = Image.open(BytesIO(render_nifti_slice(path, "sagittal", 2, None, None)[0]))
    assert coronal.size == (4, 32)
    assert sagittal.size == (6, 16)


def test_mask_skips_padding_and_nonfinite_values():
    values = np.array([[-3024, -800, np.nan], [40, np.inf, -950]], dtype=np.float32)
    _png, stats = _mask_png_from_values(values, -950, -600, "red")
    assert stats["matching_pixels"] == 2
    assert stats["eligible_pixels"] == 4


def test_threshold_interval_is_inclusive_and_exact():
    values = np.array([-1024, -950, -500, -190, 40, 300, 1500], dtype=np.float32)
    lung = (values >= -950) & (values <= -500)
    assert lung.tolist() == [False, True, True, False, False, False, False]
    exact = (values >= 300) & (values <= 300)
    assert exact.tolist() == [False, False, False, False, False, True, False]
    empty = (values >= 1300) & (values <= 1400)
    assert not empty.any()


def test_lung_and_bone_ranges_match_slice_and_volume(tmp_path):
    volume = np.full((4, 4, 3), -1000, dtype=np.float32)
    volume[1, 1, 1] = -800
    volume[1, 2, 1] = -950
    volume[2, 1, 1] = -600
    volume[2, 2, 1] = -500
    volume[0, 0, 1] = 40
    volume[0, 1, 1] = 400
    volume[0, 2, 1] = 1500
    volume[3, 3, 1] = np.nan
    image = nib.Nifti1Image(np.nan_to_num(volume, nan=-3024), np.eye(4))
    path = tmp_path / "tissues.nii"
    nib.save(image, path)
    _png, lung = nifti_threshold_png(path, "axial", 1, -950, -600, "blue")
    assert lung["matching_pixels"] == 3
    _png, bone = nifti_threshold_png(path, "axial", 1, 400, 1500, "red")
    assert bone["matching_pixels"] == 2
    _png, empty = nifti_threshold_png(path, "axial", 1, 2000, 3000, "red")
    assert empty["matching_pixels"] == 0
    payload, info = nifti_volume_bytes(path, quality="high")
    loaded = np.frombuffer(payload, dtype=np.float32).reshape(info["dimensions"], order="F")
    assert int(((loaded >= -950) & (loaded <= -600)).sum()) == 3
    assert int(((loaded >= 400) & (loaded <= 1500)).sum()) == 2
    assert int(((loaded >= 2000) & (loaded <= 3000)).sum()) == 0


def test_lung_range_matches_on_slice_and_in_volume_bytes(tmp_path):
    volume = np.full((4, 4, 3), -1000, dtype=np.float32)
    volume[1, 1, 1] = -700
    volume[1, 2, 1] = -950
    volume[2, 1, 1] = -450
    volume[2, 2, 1] = -449
    volume[0, 0, 1] = 40
    volume[3, 3, 1] = 800
    image = nib.Nifti1Image(volume, np.eye(4))
    path = tmp_path / "lung.nii"
    nib.save(image, path)
    _png, stats = nifti_threshold_png(path, "axial", 1, -950, -450, "blue")
    assert stats["matching_pixels"] == 3
    assert stats["value_min"] == -1000
    assert stats["value_max"] == 800
    payload, info = nifti_volume_bytes(path, quality="high")
    loaded = np.frombuffer(payload, dtype=np.float32).reshape(info["dimensions"], order="F")
    selected = (loaded >= -950) & (loaded <= -450)
    assert int(selected.sum()) == 3
    assert set(np.unique(loaded).tolist()) == {-1000.0, -950.0, -700.0, -450.0, -449.0, 40.0, 800.0}


def test_volume_downsample_keeps_source_samples(tmp_path):
    volume = np.zeros((64, 64, 520), dtype=np.float32)
    volume[0, 0, 0] = -1024
    volume[-1, -1, -1] = 300
    reduced, _, preview = _downsample(volume, (1, 1, 1), "preview", nearest=True)
    assert preview is True
    flat = set(np.unique(reduced).tolist())
    assert flat <= {0.0, -1024.0, 300.0}
    image = nib.Nifti1Image(volume, np.eye(4))
    path = tmp_path / "block.nii"
    nib.save(image, path)
    payload, info = nifti_volume_bytes(path, quality="preview")
    loaded = np.frombuffer(payload, dtype=np.float32)
    assert set(np.unique(loaded).tolist()) <= {0.0, -1024.0, 300.0}
    assert info["dimensions"] == list(reduced.shape)


def test_jpeg2000_thumbnail_is_jpeg():
    payload = dicom_thumbnail_jpeg(SAMPLE)
    image = Image.open(BytesIO(payload))
    assert image.format == "JPEG"
    assert image.size[0] <= 512


def test_dicom_volume_preserves_calibrated_hu(tmp_path):
    """3D volume scalars must stay in HU — never display-windowed to 0–255."""
    import shutil

    assert CT_SMALL.is_file()
    dataset = pydicom.dcmread(str(CT_SMALL))
    frame = calibrated_ct_pixels(dataset)
    assert float(np.nanmin(frame)) < -500
    assert float(np.nanmax(frame)) > 400

    instances = []
    for index in range(12):
        target = tmp_path / f"ct_{index:03d}.dcm"
        shutil.copy(CT_SMALL, target)
        instances.append(target)

    payload, info = dicom_volume_bytes(instances, "preview")
    values = np.frombuffer(payload, dtype=np.float32)
    assert info["dtype"] == "float32"
    assert info["intensity_unit"] == "HU"
    assert info["value_min"] < -500
    assert info["value_max"] > 400
    assert float(values.min()) < -500
    assert float(values.max()) > 400
    # Must not look like 8-bit display data.
    assert not (0 <= float(values.min()) <= 1 and 200 <= float(values.max()) <= 255)


def test_nifti_volume_preserves_native_intensities(tmp_path):
    volume = np.zeros((32, 32, 16), dtype=np.float32)
    volume[8:24, 8:24, 4:12] = 180.0
    volume[10:14, 10:14, 6:10] = 900.0
    path = tmp_path / "native.nii"
    nib.save(nib.Nifti1Image(volume, np.eye(4)), path)
    payload, info = nifti_volume_bytes(path, "preview")
    values = np.frombuffer(payload, dtype=np.float32)
    assert info["dtype"] == "float32"
    assert info["value_max"] >= 180
    assert float(values.max()) >= 180
