import numpy as np

from services.vessel_enhancement import frangi_2d, frangi_3d, selective_display, sigma_range


def test_bright_line_has_a_higher_vesselness_than_the_background():
    image = np.zeros((64, 64), dtype=np.float32)
    image[30:34, 8:56] = 200
    response = frangi_2d(image, sigma_range("fine", 1, 2, 0.5), bright=True)
    assert response[32, 32] > response[8, 8]
    assert response.max() <= 1


def test_invalid_sigma_range_is_rejected():
    try:
        sigma_range("custom", 5, 1, 1)
    except ValueError:
        return
    raise AssertionError("expected an invalid range")


def test_tube_scores_higher_than_a_sheet_or_a_sphere():
    tube = np.zeros((28, 28, 28), dtype=np.float32)
    tube[12:16, 12:16, :] = 200
    sheet = np.zeros((28, 28, 28), dtype=np.float32)
    sheet[12:16, :, :] = 200
    sphere = np.zeros((28, 28, 28), dtype=np.float32)
    zz, yy, xx = np.ogrid[:28, :28, :28]
    sphere[(zz - 14) ** 2 + (yy - 14) ** 2 + (xx - 14) ** 2 <= 9] = 200
    tube_score = float(frangi_3d(tube, (1, 1, 1), [1.5])[14, 14, 14])
    sheet_score = float(frangi_3d(sheet, (1, 1, 1), [1.5])[14, 14, 14])
    sphere_score = float(frangi_3d(sphere, (1, 1, 1), [1.5])[14, 14, 14])
    assert tube_score > sheet_score
    assert tube_score > sphere_score


def test_zero_vesselness_hides_the_volume():
    intensity = np.full((4, 4, 4), 120, dtype=np.float32)
    shown = selective_display(intensity, np.zeros_like(intensity), gate=0.2, strength=1)
    assert np.all(shown == -9000)


def test_full_vesselness_keeps_original_intensity():
    intensity = np.arange(8, dtype=np.float32).reshape(2, 2, 2)
    shown = selective_display(intensity, np.ones_like(intensity), gate=0.2, strength=1)
    assert np.array_equal(shown, intensity)


def test_only_the_tube_remains_visible():
    intensity = np.full((6, 6, 6), 80, dtype=np.float32)
    vessel = np.zeros_like(intensity)
    vessel[2:4, 2:4, :] = 1
    shown = selective_display(intensity, vessel, gate=0.4, strength=1)
    assert np.all(shown[2:4, 2:4, :] == 80)
    assert np.all(shown[0, :, :] == -9000)


def test_zero_strength_hides_enhancement():
    intensity = np.full((3, 3, 3), 50, dtype=np.float32)
    shown = selective_display(intensity, np.ones_like(intensity), gate=0.2, strength=0)
    assert np.all(shown == -9000)


def test_border_is_not_the_strongest_response():
    volume = np.zeros((28, 28, 28), dtype=np.float32)
    volume[12:16, 12:16, 4:24] = 180
    response = frangi_3d(volume, (0.7, 0.7, 2.5), [2.0])
    assert float(response[14, 14, 14]) > float(response[0, 14, 14])
    assert float(response.max()) == float(response[2:-2, 2:-2, 2:-2].max())


def test_3d_tube_scores_higher_than_background():
    volume = np.zeros((28, 28, 28), dtype=np.float32)
    volume[12:16, 12:16, :] = 200
    response = frangi_3d(volume, (1, 1, 1), [1.5], bright=True)
    assert response.shape == volume.shape
    assert float(response[14, 14, 14]) > float(response[4, 4, 4])
    assert float(response[14, 14, 14]) > 0.2


def test_dark_tube_uses_inverted_polarity():
    volume = np.full((28, 28, 28), 200, dtype=np.float32)
    volume[12:16, 12:16, :] = 20
    response = frangi_3d(volume, (1, 1, 1), [1.5], bright=False)
    assert float(response[14, 14, 14]) > float(response[4, 4, 4])
