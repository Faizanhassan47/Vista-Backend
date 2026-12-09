"""CPU Frangi vesselness for radiology slices. The source image is never modified."""
from __future__ import annotations

import numpy as np

PRESETS = {
    "fine": (1.0, 2.0, 0.5),
    "medium": (2.0, 4.0, 1.0),
    "large": (3.0, 6.0, 1.0),
    "all": (1.0, 5.0, 1.0),
}


def selective_display(intensity, vesselness, gate=0.44, strength=1.0, empty=-9000.0):
    """Render-only scalars. Zero vesselness and zero strength become the empty value. Intensities are not modified."""
    source = np.asarray(intensity, dtype=np.float32)
    response = np.asarray(vesselness, dtype=np.float32)
    span = max(1.0 - float(gate), 1e-6)
    emphasis = np.clip((response - float(gate)) / span, 0, 1) * float(strength)
    return np.where(emphasis <= 0, np.float32(empty), source).astype(np.float32)


def sigma_range(preset: str, minimum: float, maximum: float, step: float) -> list[float]:
    if preset in PRESETS:
        minimum, maximum, step = PRESETS[preset]
    minimum = float(minimum)
    maximum = float(maximum)
    step = float(step)
    if minimum <= 0 or maximum < minimum or step <= 0:
        raise ValueError("Sigma range is invalid")
    values = []
    current = minimum
    while current <= maximum + 1e-6 and len(values) < 12:
        values.append(round(current, 4))
        current += step
    if not values:
        raise ValueError("Sigma range is empty")
    return values


def frangi_2d(image: np.ndarray, sigmas: list[float], alpha: float = 0.5, beta: float = 0.5, gamma: float | None = None, bright: bool = True) -> np.ndarray:
    """Multiscale 2D Frangi vesselness. Returns a continuous response in 0..1 for display."""
    import cv2
    source = np.asarray(image, dtype=np.float32)
    if source.ndim != 2 or source.size == 0:
        raise ValueError("Vessel enhancement needs a 2D slice")
    work = source if bright else -source
    finite = work[np.isfinite(work)]
    if finite.size == 0:
        raise ValueError("The slice has no finite intensities")
    if gamma is None or gamma <= 0:
        gamma = float(np.percentile(np.abs(finite), 50)) or 1.0
    alpha = max(float(alpha), 1e-3)
    beta = max(float(beta), 1e-3)
    vessel = np.zeros(work.shape, dtype=np.float32)
    for sigma in sigmas:
        blurred = cv2.GaussianBlur(work, (0, 0), sigmaX=float(sigma), sigmaY=float(sigma), borderType=cv2.BORDER_REFLECT)
        hxx = cv2.Sobel(blurred, cv2.CV_32F, 2, 0, ksize=3)
        hyy = cv2.Sobel(blurred, cv2.CV_32F, 0, 2, ksize=3)
        hxy = cv2.Sobel(blurred, cv2.CV_32F, 1, 1, ksize=3)
        scale = float(sigma) ** 2
        hxx *= scale
        hyy *= scale
        hxy *= scale
        tmp = np.sqrt(np.maximum((hxx - hyy) ** 2 + 4.0 * hxy ** 2, 0))
        first = 0.5 * (hxx + hyy + tmp)
        second = 0.5 * (hxx + hyy - tmp)
        swap = np.abs(first) > np.abs(second)
        lam1 = np.where(swap, second, first)
        lam2 = np.where(swap, first, second)
        rb = np.abs(lam1) / np.maximum(np.abs(lam2), 1e-6)
        structureness = np.sqrt(lam1 ** 2 + lam2 ** 2)
        response = np.exp(-(rb ** 2) / (2 * alpha ** 2)) * (1 - np.exp(-(structureness ** 2) / (2 * beta ** 2 * gamma ** 2)))
        response = np.where(lam2 < 0, response, 0).astype(np.float32)
        np.maximum(vessel, response, out=vessel)
    peak = float(vessel.max())
    if peak <= 0:
        return vessel
    return vessel / peak


def frangi_3d(volume: np.ndarray, spacing, sigmas_mm: list[float], alpha: float = 0.5, beta: float = 0.5, gamma: float | None = None, bright: bool = True, cancelled=None) -> np.ndarray:
    """Multiscale 3D Frangi vesselness. `spacing` is millimeters per axis, matching the volume axes."""
    from scipy.ndimage import gaussian_filter
    source = np.asarray(volume, dtype=np.float32)
    if source.ndim != 3 or source.size == 0:
        raise ValueError("3D vessel enhancement needs a volume")
    spacing = tuple(float(value) if float(value) > 0 else 1.0 for value in spacing)
    work = np.array(source if bright else -source, dtype=np.float32, copy=True)
    finite = work[np.isfinite(work)]
    if finite.size == 0:
        raise ValueError("The volume has no finite intensities")
    alpha = max(float(alpha), 1e-3)
    beta = max(float(beta), 1e-3)
    vessel = np.zeros(work.shape, dtype=np.float32)
    for sigma_mm in sigmas_mm:
        if cancelled and cancelled():
            raise RuntimeError("Processing was cancelled")
        sigma_vox = tuple(max(float(sigma_mm) / step, 0.5) for step in spacing)
        # nearest avoids the mirrored ridges that reflect-padding creates on the volume faces
        blurred = gaussian_filter(work, sigma=sigma_vox, mode="nearest").astype(np.float32, copy=False)
        gx, gy, gz = np.gradient(blurred, spacing[0], spacing[1], spacing[2], edge_order=1)
        hxx, hxy, hxz = np.gradient(gx, spacing[0], spacing[1], spacing[2], edge_order=1)
        _hyx, hyy, hyz = np.gradient(gy, spacing[0], spacing[1], spacing[2], edge_order=1)
        _hzx, _hzy, hzz = np.gradient(gz, spacing[0], spacing[1], spacing[2], edge_order=1)
        scale = float(sigma_mm) ** 2
        hessian = np.stack([
            np.stack([hxx, hxy, hxz], axis=-1),
            np.stack([hxy, hyy, hyz], axis=-1),
            np.stack([hxz, hyz, hzz], axis=-1),
        ], axis=-2).astype(np.float32) * scale
        eigenvalues = np.linalg.eigvalsh(hessian.reshape(-1, 3, 3)).reshape(work.shape + (3,))
        order = np.argsort(np.abs(eigenvalues), axis=-1)
        eigenvalues = np.take_along_axis(eigenvalues, order, axis=-1)
        lam1 = eigenvalues[..., 0]
        lam2 = eigenvalues[..., 1]
        lam3 = eigenvalues[..., 2]
        ra = np.abs(lam2) / np.maximum(np.abs(lam3), 1e-6)
        rb = np.abs(lam1) / np.maximum(np.sqrt(np.abs(lam2 * lam3)), 1e-6)
        structureness = np.sqrt(lam1 * lam1 + lam2 * lam2 + lam3 * lam3)
        finite_s = structureness[np.isfinite(structureness)]
        # Frangi c is half the Hessian norm at this scale, not the image intensity.
        gamma_scale = gamma if gamma and gamma > 0 else (float(np.percentile(finite_s, 99)) * 0.5 if finite_s.size else 1.0)
        gamma_scale = max(gamma_scale, 1e-6)
        response = (1 - np.exp(-(ra ** 2) / (2 * alpha ** 2))) * np.exp(-(rb ** 2) / (2 * beta ** 2)) * (1 - np.exp(-(structureness ** 2) / (2 * gamma_scale ** 2)))
        tubular = np.isfinite(response) & (lam2 < 0) & (lam3 < 0)
        response = np.where(tubular, response, 0).astype(np.float32)
        response[:2, :, :] = 0
        response[-2:, :, :] = 0
        response[:, :2, :] = 0
        response[:, -2:, :] = 0
        response[:, :, :2] = 0
        response[:, :, -2:] = 0
        np.maximum(vessel, response, out=vessel)
        del blurred, hessian, eigenvalues, response
    vessel = np.nan_to_num(vessel, nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.nanmax(vessel))
    if peak <= 0:
        return vessel
    return vessel / peak


import threading
from uuid import uuid4

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_RUNNING = 0
_MAX_JOBS = 1


def start_volume_job(loader, cache_key: str) -> dict:
    """Return a completed or running job for the same scan and parameters. A different request cancels the active one."""
    global _RUNNING
    with _LOCK:
        for job_id, job in _JOBS.items():
            if job.get("key") == cache_key and job["status"] in {"queued", "running", "completed"}:
                return {"job_id": job_id, "status": job["status"], "cached": job["status"] == "completed"}
        for job in _JOBS.values():
            if job["status"] in {"queued", "running"}:
                job["cancel"] = True
        job_id = uuid4().hex
        _JOBS[job_id] = {"key": cache_key, "status": "queued", "stage": "Queued", "progress": 0, "error": None, "cancel": False, "volume": None, "info": None}

    def run():
        global _RUNNING
        job = _JOBS[job_id]
        acquired = False
        try:
            while True:
                with _LOCK:
                    if job["cancel"]:
                        raise RuntimeError("Processing was cancelled")
                    if _RUNNING < _MAX_JOBS:
                        _RUNNING += 1
                        acquired = True
                        break
                threading.Event().wait(0.2)
            job["status"] = "running"
            job["stage"] = "Loading medical volume"
            job["progress"] = 5
            volume, spacing, info = loader()
            if job["cancel"]:
                raise RuntimeError("Processing was cancelled")
            job["stage"] = "Calculating 3D Hessian vesselness"
            job["progress"] = 25
            result = frangi_3d(
                volume, spacing, info["sigmas"], alpha=info["alpha"], beta=info["beta"], bright=info["bright"],
                cancelled=lambda: job["cancel"],
            )
            flat = result.ravel()
            nonzero = int(np.count_nonzero(flat))
            percentiles = np.percentile(flat, [50, 90, 95, 99]).tolist() if flat.size else [0, 0, 0, 0]
            stats = {
                "dimensions": list(result.shape),
                "dtype": "float32",
                "spacing": [float(v) for v in spacing],
                "input_min": float(np.nanmin(volume)),
                "input_max": float(np.nanmax(volume)),
                "vessel_min": float(np.nanmin(flat)) if flat.size else 0,
                "vessel_max": float(np.nanmax(flat)) if flat.size else 0,
                "vessel_mean": float(np.nanmean(flat)) if flat.size else 0,
                "p50": float(percentiles[0]),
                "p90": float(percentiles[1]),
                "p95": float(percentiles[2]),
                "p99": float(percentiles[3]),
                "nonzero_fraction": nonzero / max(flat.size, 1),
                "nan_count": int(np.isnan(volume).sum()),
                "inf_count": int(np.isinf(volume).sum()),
            }
            import logging
            logging.getLogger("vista.vessel").info(
                "vessel job %s key=%s dims=%s spacing=%s sigmas=%s bright=%s range=%.4f..%.4f mean=%.4f p99=%.4f nonzero=%.4f",
                job_id, cache_key, stats["dimensions"], stats["spacing"], info.get("sigmas"), info.get("bright"),
                stats["vessel_min"], stats["vessel_max"], stats["vessel_mean"], stats["p99"], stats["nonzero_fraction"],
            )
            job["volume"] = np.asfortranarray(result, dtype=np.float32)
            job["info"] = {**info, "key": cache_key, "value_max": stats["vessel_max"], **stats}
            job["stage"] = "Completed"
            job["progress"] = 100
            job["status"] = "completed"
        except Exception as exc:
            job["status"] = "cancelled" if job.get("cancel") else "failed"
            job["error"] = "Processing was cancelled" if job.get("cancel") else str(exc)
            job["stage"] = job["status"].capitalize()
        finally:
            if acquired:
                with _LOCK:
                    _RUNNING = max(0, _RUNNING - 1)

    threading.Thread(target=run, daemon=True).start()
    return {"job_id": job_id, "status": "queued", "cached": False}


def job_status(job_id: str) -> dict | None:
    job = _JOBS.get(job_id)
    if not job:
        return None
    status = job["status"]
    if job.get("cancel") and status in {"queued", "running"}:
        status = "cancelling"
    return {"job_id": job_id, "status": status, "stage": job["stage"], "progress": job["progress"], "error": job["error"]}


def cancel_job(job_id: str) -> bool:
    job = _JOBS.get(job_id)
    if not job:
        return False
    job["cancel"] = True
    return True


def job_volume(job_id: str):
    job = _JOBS.get(job_id)
    if not job or job["status"] != "completed" or job["volume"] is None:
        return None
    return job["volume"], job["info"]
