"""Indicator calculation tests (CONSTR_65).

Assert the spectral formulas, the area conversion and the data-driven change/uncertainty
engine against hand-computed values.
"""
import numpy as np

from app.indicators import spectral
from app.indicators.change import PeriodMeasurement, combine, unavailable


def test_ndvi_formula():
    assert abs(float(spectral.ndvi(np.array([0.4]), np.array([0.1]))[0]) - 0.6) < 1e-9


def test_mndwi_formula():
    assert abs(float(spectral.mndwi(np.array([0.3]), np.array([0.1]))[0]) - 0.5) < 1e-9


def test_ndbi_formula():
    assert abs(float(spectral.ndbi(np.array([0.3]), np.array([0.2]))[0]) - 0.2) < 1e-9


def test_ndti_and_ndci():
    assert abs(float(spectral.ndti(np.array([0.3]), np.array([0.1]))[0]) - 0.5) < 1e-9
    assert abs(float(spectral.ndci(np.array([0.4]), np.array([0.2]))[0]) - (0.2 / 0.6)) < 1e-9


def test_dnbr_is_pre_minus_post():
    pre = spectral.nbr(np.array([0.5]), np.array([0.1]))
    post = spectral.nbr(np.array([0.2]), np.array([0.3]))
    expected = float(pre[0]) - float(post[0])
    assert abs(float(spectral.dnbr(pre, post)[0]) - expected) < 1e-9


def test_division_by_zero_is_nan_not_crash():
    out = spectral.ndvi(np.array([0.0]), np.array([0.0]))
    assert np.isnan(out[0])


def test_mask_area_hectares_uses_pixel_area():
    mask = np.ones((10, 10), dtype=bool)  # 100 pixels
    assert spectral.mask_area_ha(mask, 100.0) == 1.0  # 100 * 100 m2 = 1 ha


def test_change_difference_and_scene_count():
    before = PeriodMeasurement(scene_values=[10.0, 12.0], scene_evidence_ids=["a", "b"], threshold_sensitivity=[0.5, 0.5])
    after = PeriodMeasurement(scene_values=[16.0, 18.0], scene_evidence_ids=["c", "d"], threshold_sensitivity=[0.5, 0.5])
    change = combine("water_area", "hectares", before, after)
    assert change.before == 11.0 and change.after == 17.0 and change.difference == 6.0
    assert change.before_scene_count == 2 and change.after_scene_count == 2
    assert change.measured is True


def test_uncertainty_is_data_driven_not_constant():
    tight = combine(
        "water_area", "hectares",
        PeriodMeasurement(scene_values=[10.0, 10.0], scene_evidence_ids=["a", "b"], threshold_sensitivity=[0.1, 0.1]),
        PeriodMeasurement(scene_values=[12.0, 12.0], scene_evidence_ids=["c", "d"], threshold_sensitivity=[0.1, 0.1]),
    )
    wide = combine(
        "water_area", "hectares",
        PeriodMeasurement(scene_values=[6.0, 14.0], scene_evidence_ids=["a", "b"], threshold_sensitivity=[0.1, 0.1]),
        PeriodMeasurement(scene_values=[8.0, 16.0], scene_evidence_ids=["c", "d"], threshold_sensitivity=[0.1, 0.1]),
    )
    assert wide.uncertainty > tight.uncertainty  # spread across scenes drives uncertainty


def test_no_scenes_is_unavailable_not_zero():
    change = combine("water_area", "hectares", PeriodMeasurement(), PeriodMeasurement())
    assert change.measured is False
    assert change.before is None and change.after is None and change.difference is None
