"""Authenticated slice rendering for DICOM stacks and 3D NIfTI volumes."""
from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image

from app.services.imaging.image_validation import ImageValidationError
from app.services.radiology.nrrd_reader import open_scalar_volume


def _png(values: np.ndarray) -> bytes:
    image = Image.fromarray(np.ascontiguousarray(values), mode="L")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def threshold_display_window(low: float, high: float) -> tuple[float, float]:
    """Map the selected interval onto gray 32–255 so the darkest selected sample stays visible."""
    span = max(float(high) - float(low), 1.0)
    # The selected interval occupies gray about 31–224, so the lowest selected HU is not black.
    width = span / 0.76
    center = float(low) + 0.38 * width
    return center, width


def threshold_grayscale(values: np.ndarray, low: float, high: float, center: float | None, width: float | None) -> np.ndarray:
    """Keep calibrated samples inside the inclusive range and hide the rest.

    Membership uses the calibrated scalars. Brightness uses `center` and `width`
    when both are set, otherwise a window fitted to the selected interval.
    Samples outside the range stay 0. The source array is not modified.
    """
    if low > high:
        raise ImageValidationError("Maximum must be greater than or equal to minimum")
    if center is None or width is None or width <= 0:
        center, width = threshold_display_window(low, high)
    display = _window(values, center, width)
    selected = np.isfinite(values) & (values >= low) & (values <= high)
    return np.where(selected, display, 0).astype(np.uint8)


def _window(values: np.ndarray, center: float | None, width: float | None) -> np.ndarray:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return np.zeros(values.shape, dtype=np.uint8)
    if center is None or width is None or width <= 0:
        low, high = np.percentile(finite, [1, 99])
        if high <= low:
            low, high = float(finite.min()), float(finite.max() or finite.min() + 1)
    else:
        low, high = center - width / 2, center + width / 2
    scaled = np.clip((values - low) / max(high - low, 1e-6), 0, 1)
    return (scaled * 255).astype(np.uint8)


def _first_number(value):
    if value is None:
        return None
    item = value[0] if isinstance(value, (list, tuple)) else value
    try:
        return float(item)
    except (TypeError, ValueError):
        return None


def render_dicom_frame(path, center: float | None, width: float | None, min_value: float | None = None, max_value: float | None = None, display_center: float | None = None, display_width: float | None = None) -> bytes:
    import pydicom
    from pydicom.pixels import apply_modality_lut

    dataset = pydicom.dcmread(str(path))
    syntax = str(getattr(getattr(dataset, "file_meta", None), "TransferSyntaxUID", "") or "")
    try:
        pixels = dataset.pixel_array
    except Exception as exc:
        raise ImageValidationError(f"Transfer syntax {syntax or 'unknown'} could not be decoded: {exc}") from exc
    if pixels.ndim == 3:
        pixels = pixels[0]
    try:
        pixels = apply_modality_lut(pixels, dataset).astype(np.float32)
    except Exception:
        pixels = pixels.astype(np.float32) * float(getattr(dataset, "RescaleSlope", 1) or 1) + float(getattr(dataset, "RescaleIntercept", 0) or 0)
    if center is None or width is None:
        center = center if center is not None else _first_number(getattr(dataset, "WindowCenter", None))
        width = width if width is not None else _first_number(getattr(dataset, "WindowWidth", None))
    if min_value is not None and max_value is not None:
        display = threshold_grayscale(pixels, min_value, max_value, display_center, display_width)
    else:
        display = _window(pixels, center, width)
    if str(getattr(dataset, "PhotometricInterpretation", "")).upper() == "MONOCHROME1":
        display = np.where(display > 0, 255 - display, 0).astype(np.uint8)
    return _png(display)


def _jpeg(png: bytes) -> bytes:
    image = Image.open(BytesIO(png)).convert("RGB")
    image.thumbnail((512, 512))
    output = BytesIO()
    image.save(output, format="JPEG", quality=82)
    return output.getvalue()


COLORS = {
    "red": (239, 68, 68),
    "green": (34, 197, 94),
    "blue": (59, 130, 246),
    "yellow": (234, 179, 8),
}


def _dicom_frame_pixels(dataset, frame_index: int = 0):
    """Return a 2D pixel array for one frame from a single- or multi-frame DICOM."""
    pixels = dataset.pixel_array
    if pixels.ndim == 2:
        return pixels
    if pixels.ndim == 3:
        # Multi-frame: (frames, rows, cols) or RGB (rows, cols, 3)
        if pixels.shape[-1] in {3, 4} and pixels.shape[0] > 4:
            raise ImageValidationError("Color DICOM frames cannot be thresholded as intensity volumes")
        if pixels.shape[0] <= 4 and pixels.shape[-1] in {3, 4}:
            raise ImageValidationError("Color DICOM frames cannot be thresholded as intensity volumes")
        index = max(0, min(int(frame_index), pixels.shape[0] - 1))
        return pixels[index]
    raise ImageValidationError("Unsupported DICOM pixel array shape")


def _apply_modality_values(dataset, pixels):
    """Apply modality calibration once. Never applies VOI/windowing to 0–255 display."""
    from pydicom.pixels import apply_modality_lut

    raw = np.asarray(pixels)
    has_modality_lut = bool(getattr(dataset, "ModalityLUTSequence", None))
    has_rescale = hasattr(dataset, "RescaleSlope") or hasattr(dataset, "RescaleIntercept")
    slope = float(getattr(dataset, "RescaleSlope", 1) or 1)
    intercept = float(getattr(dataset, "RescaleIntercept", 0) or 0)

    if has_modality_lut:
        try:
            values = apply_modality_lut(raw, dataset)
        except Exception:
            values = raw.astype(np.float32) * slope + intercept
    elif has_rescale:
        # Explicit single rescale — avoids any display/VOI path.
        values = raw.astype(np.float32, copy=False) * slope + intercept
    else:
        try:
            values = apply_modality_lut(raw, dataset)
        except Exception:
            values = raw.astype(np.float32, copy=False)

    values = np.asarray(values, dtype=np.float32)
    padding = getattr(dataset, "PixelPaddingValue", None)
    if padding is not None:
        try:
            values = np.where(raw.astype(np.float32) == float(padding), np.nan, values)
        except (TypeError, ValueError):
            pass
    return values


def _volume_scalar_stats(values: np.ndarray) -> dict:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return {"value_min": None, "value_max": None, "dtype": str(values.dtype)}
    return {
        "value_min": float(finite.min()),
        "value_max": float(finite.max()),
        "dtype": "float32",
    }


def calibrated_ct_pixels(dataset, frame_index: int = 0):
    """Return Hounsfield values for a CT dataset, or raise if they are not HU."""
    modality = str(getattr(dataset, "Modality", "") or "").upper()
    if modality != "CT":
        raise ImageValidationError("HU thresholding is only available for CT images")
    rescale_type = str(getattr(dataset, "RescaleType", "") or "").strip().upper()
    has_lut = bool(getattr(dataset, "ModalityLUTSequence", None))
    has_rescale = hasattr(dataset, "RescaleSlope") or hasattr(dataset, "RescaleIntercept")
    # Many clinical CTs omit RescaleType or set a vendor string; slope/intercept still yield HU.
    if rescale_type and rescale_type not in {"HU", "HOUNSFIELD"} and not (has_lut or has_rescale):
        raise ImageValidationError(f"RescaleType {rescale_type} is not Hounsfield units")
    if not has_lut and not has_rescale:
        raise ImageValidationError("This CT image has no Hounsfield calibration")
    try:
        pixels = _dicom_frame_pixels(dataset, frame_index)
    except Exception as exc:
        syntax = str(getattr(getattr(dataset, "file_meta", None), "TransferSyntaxUID", "") or "")
        raise ImageValidationError(f"Transfer syntax {syntax or 'unknown'} could not be decoded: {exc}") from exc
    try:
        return _apply_modality_values(dataset, pixels)
    except Exception as exc:
        raise ImageValidationError(f"Modality transformation failed: {exc}") from exc


def dicom_intensity_pixels(dataset, frame_index: int = 0):
    """Return modality-rescaled intensities for any single-frame radiology DICOM."""
    try:
        pixels = _dicom_frame_pixels(dataset, frame_index)
    except ImageValidationError:
        raise
    except Exception as exc:
        syntax = str(getattr(getattr(dataset, "file_meta", None), "TransferSyntaxUID", "") or "")
        raise ImageValidationError(f"Transfer syntax {syntax or 'unknown'} could not be decoded: {exc}") from exc
    return _apply_modality_values(dataset, pixels)


def _mask_png_from_values(values: np.ndarray, low: float, high: float, color: str) -> tuple[bytes, dict]:
    if low > high:
        raise ImageValidationError("Maximum must be greater than or equal to minimum")
    eligible = np.isfinite(values)
    mask = eligible & (values >= low) & (values <= high)
    rgb = COLORS.get(color, COLORS["red"])
    image = np.zeros((*mask.shape, 4), dtype=np.uint8)
    image[mask] = (*rgb, 255)
    buffer = BytesIO()
    Image.fromarray(image, mode="RGBA").save(buffer, format="PNG")
    eligible_count = int(eligible.sum())
    matching = int(mask.sum())
    return buffer.getvalue(), {
        "min_hu": low,
        "max_hu": high,
        "matching_pixels": matching,
        "eligible_pixels": eligible_count,
        "width": int(mask.shape[1]),
        "height": int(mask.shape[0]),
        "percentage": round(100 * matching / eligible_count, 2) if eligible_count else 0,
        "value_min": float(np.nanmin(values)) if eligible_count else None,
        "value_max": float(np.nanmax(values)) if eligible_count else None,
    }


def hu_mask_png(path, min_hu: float, max_hu: float, color: str = "red", frame_index: int = 0) -> tuple[bytes, dict]:
    import pydicom

    dataset = pydicom.dcmread(str(path))
    values = calibrated_ct_pixels(dataset, frame_index=frame_index)
    return _mask_png_from_values(values, min_hu, max_hu, color)


def dicom_intensity_mask_png(path, low: float, high: float, color: str = "red", frame_index: int = 0) -> tuple[bytes, dict]:
    """Threshold a DICOM frame using modality-rescaled intensities (CT HU or native MR/etc.)."""
    import pydicom

    dataset = pydicom.dcmread(str(path))
    modality = str(getattr(dataset, "Modality", "") or "").upper()
    if modality == "CT":
        try:
            values = calibrated_ct_pixels(dataset, frame_index=frame_index)
        except ImageValidationError:
            values = dicom_intensity_pixels(dataset, frame_index=frame_index)
    else:
        values = dicom_intensity_pixels(dataset, frame_index=frame_index)
    return _mask_png_from_values(values, low, high, color)


def dicom_thumbnail_jpeg(path) -> bytes:
    return _jpeg(render_dicom_frame(path, None, None))


def nifti_thumbnail_jpeg(path) -> bytes:
    payload, _count = render_nifti_slice(path, "axial", 0, None, None)
    return _jpeg(payload)


def _nifti_geometry(image):
    import nibabel as nib
    if len(image.shape) != 3:
        raise ImageValidationError("Only 3D NIfTI volumes can be displayed")
    codes = nib.aff2axcodes(image.affine)
    if any(code == "?" or not code for code in codes):
        raise ImageValidationError("NIfTI affine does not define an anatomical orientation")
    zooms = tuple(float(value) for value in image.header.get_zooms()[:3])
    if any(value <= 0 for value in zooms):
        raise ImageValidationError("NIfTI voxel spacing is missing or invalid")
    return codes, zooms


def _axis_for(codes, letters):
    for index, code in enumerate(codes):
        if code in letters:
            return index
    raise ImageValidationError("NIfTI orientation is missing an anatomical axis")


def nifti_plane_counts(path) -> dict:
    import nibabel as nib
    image = open_scalar_volume(path)
    codes, _zooms = _nifti_geometry(image)
    return {
        "axial": int(image.shape[_axis_for(codes, "SI")]),
        "coronal": int(image.shape[_axis_for(codes, "AP")]),
        "sagittal": int(image.shape[_axis_for(codes, "LR")]),
    }


def _display_plane(values, row_code, col_code, row_spacing, col_spacing, plane):
    """Return the slice with the anatomical vertical axis as image rows.

    Head or anterior is at the top, and the patient's right or anterior is at
    the left. Spacing is returned in that same row, column order.
    """
    top = "A" if plane == "axial" else "S"
    left = "A" if plane == "sagittal" else "R"
    vertical = {top, "P" if top == "A" else "I"}
    if row_code not in vertical:
        values = np.transpose(values)
        row_code, col_code = col_code, row_code
        row_spacing, col_spacing = col_spacing, row_spacing
    if row_code == top:
        values = np.flipud(values)
    if col_code == left:
        values = np.fliplr(values)
    return np.ascontiguousarray(values), float(row_spacing), float(col_spacing)


def _match_spacing(values, row_spacing, col_spacing):
    """One linear resample so displayed pixels match the finer in-plane spacing."""
    import cv2
    target = min(row_spacing, col_spacing)
    height = max(1, int(round(values.shape[0] * row_spacing / target)))
    width = max(1, int(round(values.shape[1] * col_spacing / target)))
    if (height, width) == values.shape:
        return values
    return cv2.resize(values, (width, height), interpolation=cv2.INTER_LINEAR)


def render_nifti_slice(path, plane: str, index: int, center: float | None, width: float | None, min_value: float | None = None, max_value: float | None = None, display_center: float | None = None, display_width: float | None = None) -> tuple[bytes, int]:
    import nibabel as nib
    image = open_scalar_volume(path)
    codes, zooms = _nifti_geometry(image)
    plane = plane if plane in {"axial", "coronal", "sagittal"} else "axial"
    through = {"axial": "SI", "coronal": "AP", "sagittal": "LR"}[plane]
    axis = _axis_for(codes, through)
    count = int(image.shape[axis])
    index = min(max(int(index), 0), count - 1)
    data = np.asanyarray(image.dataobj[tuple(slice(None) if part != axis else index for part in range(3))], dtype=np.float32)
    row_axis, col_axis = [part for part in range(3) if part != axis]
    data, row_spacing, col_spacing = _display_plane(data, codes[row_axis], codes[col_axis], zooms[row_axis], zooms[col_axis], plane)
    data = _match_spacing(data, row_spacing, col_spacing)
    if min_value is not None and max_value is not None:
        display = threshold_grayscale(data, min_value, max_value, display_center, display_width)
    else:
        display = _window(data, center, width)
    return _png(display), count


TRUSTED_HU_SOURCES = {"dicom_conversion_metadata", "verified_source_series", "vista_calibration_record"}
# Keep 3D payloads small enough for browser volume ray casting.
MAX_VOLUME_VOXELS = 8_000_000
QUALITY_VOXELS = {"preview": 900_000, "balanced": 2_500_000, "high": MAX_VOLUME_VOXELS}
_VOLUME_CACHE: dict[tuple, tuple[bytes, dict]] = {}
_VOLUME_CACHE_LIMIT = 8


def _volume_cache_get(key: tuple) -> tuple[bytes, dict] | None:
    hit = _VOLUME_CACHE.get(key)
    if hit is None:
        return None
    # Simple LRU bump.
    _VOLUME_CACHE.pop(key, None)
    _VOLUME_CACHE[key] = hit
    return hit


def _volume_cache_put(key: tuple, value: tuple[bytes, dict]) -> None:
    _VOLUME_CACHE.pop(key, None)
    _VOLUME_CACHE[key] = value
    while len(_VOLUME_CACHE) > _VOLUME_CACHE_LIMIT:
        oldest = next(iter(_VOLUME_CACHE))
        _VOLUME_CACHE.pop(oldest, None)


def nifti_calibration(metadata: dict | None) -> dict:
    """HU is verified only from stored provenance, never from the intensity range or filename."""
    metadata = metadata or {}
    modality = str(metadata.get("modality") or "").upper()
    unit = str(metadata.get("intensity_unit") or "").upper()
    source = str(metadata.get("calibration_source") or "")
    if modality == "CT" and unit == "HU" and source in TRUSTED_HU_SOURCES:
        return {"modality": "CT", "intensity_unit": "HU", "calibration_status": "verified", "calibration_source": source, "hu_threshold_supported": True}
    if modality in {"MR", "MRI", "PT"}:
        return {"modality": modality, "intensity_unit": "native", "calibration_status": "not_applicable", "calibration_source": None, "hu_threshold_supported": False}
    return {"modality": modality or None, "intensity_unit": unit or "unknown", "calibration_status": "unverified", "calibration_source": source or None, "hu_threshold_supported": False}


def _nifti_display_values(path, plane: str, index: int):
    """Scaled NIfTI intensities. NiBabel's dataobj already applies scl_slope and scl_inter."""
    import nibabel as nib
    image = open_scalar_volume(path)
    codes, zooms = _nifti_geometry(image)
    plane = plane if plane in {"axial", "coronal", "sagittal"} else "axial"
    through = {"axial": "SI", "coronal": "AP", "sagittal": "LR"}[plane]
    axis = _axis_for(codes, through)
    count = int(image.shape[axis])
    index = min(max(int(index), 0), count - 1)
    data = np.asanyarray(image.dataobj[tuple(slice(None) if part != axis else index for part in range(3))], dtype=np.float32)
    row_axis, col_axis = [part for part in range(3) if part != axis]
    data, row_spacing, col_spacing = _display_plane(data, codes[row_axis], codes[col_axis], zooms[row_axis], zooms[col_axis], plane)
    data = _match_spacing(data, row_spacing, col_spacing)
    return data, count


def nifti_threshold_png(path, plane: str, index: int, low: float, high: float, color: str = "red") -> tuple[bytes, dict]:
    """Threshold scaled voxels, then nearest-resize the mask to the displayed slice.

    The grayscale slice is linearly resampled for spacing. The mask is not, so
    interpolation cannot invent intensities inside the selected range.
    """
    import cv2
    import nibabel as nib

    image = open_scalar_volume(path)
    codes, zooms = _nifti_geometry(image)
    plane = plane if plane in {"axial", "coronal", "sagittal"} else "axial"
    through = {"axial": "SI", "coronal": "AP", "sagittal": "LR"}[plane]
    axis = _axis_for(codes, through)
    count = int(image.shape[axis])
    index = min(max(int(index), 0), count - 1)
    data = np.asanyarray(image.dataobj[tuple(slice(None) if part != axis else index for part in range(3))], dtype=np.float32)
    row_axis, col_axis = [part for part in range(3) if part != axis]
    data, row_spacing, col_spacing = _display_plane(data, codes[row_axis], codes[col_axis], zooms[row_axis], zooms[col_axis], plane)
    payload, stats = _mask_png_from_values(data, low, high, color)
    displayed = _match_spacing(data, row_spacing, col_spacing)
    if displayed.shape != data.shape:
        mask = np.asarray(Image.open(BytesIO(payload)).convert("RGBA"))
        resized = cv2.resize(mask, (displayed.shape[1], displayed.shape[0]), interpolation=cv2.INTER_NEAREST)
        buffer = BytesIO()
        Image.fromarray(resized, mode="RGBA").save(buffer, format="PNG")
        payload = buffer.getvalue()
        stats["width"] = int(displayed.shape[1])
        stats["height"] = int(displayed.shape[0])
    stats["denominator"] = "scaled voxels on this slice before display resampling"
    return payload, stats


def _resample_axis(volume: np.ndarray, axis: int, new_size: int, nearest: bool = False) -> np.ndarray:
    import cv2
    if volume.shape[axis] == new_size:
        return volume
    moved = np.moveaxis(volume, axis, 0)
    flat = np.ascontiguousarray(moved.reshape(moved.shape[0], -1))
    interpolation = cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    resized = cv2.resize(flat, (flat.shape[1], new_size), interpolation=interpolation)
    return np.moveaxis(resized.reshape((new_size,) + moved.shape[1:]), 0, axis)


def _downsample(volume: np.ndarray, spacings: tuple[float, float, float], quality: str = "high", nearest: bool = False):
    limit = QUALITY_VOXELS.get(quality, QUALITY_VOXELS["balanced"])
    voxels = int(np.prod(volume.shape))
    if voxels <= limit:
        return np.ascontiguousarray(volume), spacings, False
    factor = (limit / voxels) ** (1 / 3)
    target = tuple(max(1, int(round(size * factor))) for size in volume.shape)
    reduced = volume
    for axis, size in enumerate(target):
        reduced = _resample_axis(reduced, axis, size, nearest=nearest)
    spacing = tuple(old * (src / dst) for old, src, dst in zip(spacings, volume.shape, reduced.shape))
    return np.ascontiguousarray(reduced), spacing, True


def nifti_volume_bytes(path, quality: str = "preview") -> tuple[bytes, dict]:
    from pathlib import Path
    import nibabel as nib
    path = Path(path)
    chosen = quality if quality in QUALITY_VOXELS else "preview"
    # calibrated-v2: get_fdata applies scl_slope/scl_inter; nearest downsample preserves scalars
    cache_key = ("nifti", str(path.resolve()), path.stat().st_mtime_ns, chosen, "calibrated-v2")
    cached = _volume_cache_get(cache_key)
    if cached is not None:
        return cached
    image = open_scalar_volume(path)
    values = np.asanyarray(image.dataobj, dtype=np.float32)
    zooms = tuple(float(value) for value in image.header.get_zooms()[:3])
    values, zooms, preview = _downsample(values, zooms, chosen, nearest=True)
    payload = (
        values.tobytes(order="F"),
        {
            "dimensions": list(values.shape),
            "spacing": list(zooms),
            "preview": preview,
            "quality": chosen,
            "order": "source-axes",
            "dtype": "float32",
            **_volume_scalar_stats(values),
        },
    )
    _volume_cache_put(cache_key, payload)
    return payload


def _dicom_slice_spacing_mm(datasets) -> tuple[float, str]:
    """Median spacing along the series normal from ImagePositionPatient, else SpacingBetweenSlices."""
    positions = []
    normal = None
    for dataset in datasets:
        ipp = getattr(dataset, "ImagePositionPatient", None)
        iop = getattr(dataset, "ImageOrientationPatient", None)
        if ipp is None or len(ipp) < 3:
            continue
        try:
            pos = np.asarray([float(ipp[0]), float(ipp[1]), float(ipp[2])], dtype=np.float64)
        except (TypeError, ValueError):
            continue
        if normal is None and iop is not None and len(iop) >= 6:
            try:
                row = np.asarray([float(iop[0]), float(iop[1]), float(iop[2])], dtype=np.float64)
                col = np.asarray([float(iop[3]), float(iop[4]), float(iop[5])], dtype=np.float64)
                candidate = np.cross(row, col)
                norm = float(np.linalg.norm(candidate))
                if norm > 1e-6:
                    normal = candidate / norm
            except (TypeError, ValueError):
                normal = None
        positions.append(pos)
    if len(positions) >= 2:
        if normal is None:
            normal = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        projections = [float(np.dot(pos, normal)) for pos in positions]
        projections.sort()
        deltas = [abs(b - a) for a, b in zip(projections, projections[1:]) if abs(b - a) > 1e-4]
        if deltas:
            return float(np.median(deltas)), "ImagePositionPatient"
    for dataset in datasets:
        between = getattr(dataset, "SpacingBetweenSlices", None)
        if between is not None:
            try:
                value = abs(float(between))
            except (TypeError, ValueError):
                continue
            if value > 1e-4:
                return value, "SpacingBetweenSlices"
        thickness = getattr(dataset, "SliceThickness", None)
        if thickness is not None:
            try:
                value = abs(float(thickness))
            except (TypeError, ValueError):
                continue
            if value > 1e-4:
                return value, "SliceThickness"
    return 1.0, "default"


def dicom_volume_bytes(instances, quality: str = "preview") -> tuple[bytes, dict]:
    import pydicom
    if len(instances) < 8:
        raise ImageValidationError("A single image or short series is not reconstructed as a 3D volume")
    chosen = quality if quality in QUALITY_VOXELS else "preview"
    stamp = tuple((str(path), path.stat().st_mtime_ns) for path in instances)
    cache_key = ("dicom", stamp, chosen, "calibrated-v2")
    cached = _volume_cache_get(cache_key)
    if cached is not None:
        return cached
    datasets = [pydicom.dcmread(str(path)) for path in instances]
    frames = []
    spacing = None
    intensity_unit = "native"
    for dataset in datasets:
        modality = str(getattr(dataset, "Modality", "") or "").upper()
        if modality == "CT":
            try:
                frame = calibrated_ct_pixels(dataset)
                intensity_unit = "HU"
            except ImageValidationError:
                frame = dicom_intensity_pixels(dataset)
        else:
            frame = dicom_intensity_pixels(dataset)
        # Guard: volume scalars must stay float calibrated values, never display uint8.
        frame = np.asarray(frame, dtype=np.float32)
        if frame.ndim != 2:
            raise ImageValidationError("DICOM volume frames must be single-channel 2D slices")
        frames.append(frame)
        if spacing is None:
            raw = getattr(dataset, "PixelSpacing", None)
            spacing = (float(raw[0]), float(raw[1])) if raw is not None and len(raw) == 2 else (1.0, 1.0)
    stack = np.stack(frames, axis=2)
    slice_spacing, spacing_source = _dicom_slice_spacing_mm(datasets)
    # Nearest keeps original HU samples. Linear resizing would invent attenuation values.
    values, zooms, preview = _downsample(stack.astype(np.float32), (spacing[1], spacing[0], slice_spacing), chosen, nearest=True)
    payload = (
        values.tobytes(order="F"),
        {
            "dimensions": list(values.shape),
            "spacing": list(zooms),
            "preview": preview,
            "quality": chosen,
            "order": "source-axes",
            "dtype": "float32",
            "intensity_unit": intensity_unit,
            "spacing_note": f"in-plane from PixelSpacing; slice spacing from {spacing_source}",
            **_volume_scalar_stats(values),
        },
    )
    _volume_cache_put(cache_key, payload)
    return payload
