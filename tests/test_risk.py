"""Risk levels and deductions (values made up; no data files needed)."""
import math

import pytest

from hargawajar.geo.risk import DEDUCTIBLE, FEATURE_NAMES, risk_deduction, risk_report

SAFE = dict.fromkeys(FEATURE_NAMES, 0.0) | {k: 20.0 for k in FEATURE_NAMES if k.startswith("dist_")} | {
    "elevation_m": 40.0, "above_low_ground_m": 10.0, "landslide_class": 1.0, "volcano_km": 200.0, "quake_pga": 0.1,
    "flood_survey": math.nan, "flood_survey_cm": math.nan}


def cut(**changes):
    return risk_deduction(risk_report(SAFE | changes))


def test_safe_place_has_no_deduction():
    assert cut()["share"] == 0 and all(r["level"] == "low" for r in risk_report(SAFE))


@pytest.mark.parametrize("changes, share", [
    ({"flood_river_m": 0.2}, 0.046), ({"flood_river_m": 1.5}, 0.122), ({"flood_coast_m": 0.8}, 0.122),
    ({"flood_survey": 1.0, "flood_survey_cm": 40.0}, 0.046), ({"flood_survey": 1.0, "flood_survey_cm": 250.0}, 0.122),
    ({"flood_survey": 1.0}, 0.046), ({"sinking_cm_yr": 9.0}, 0.122), ({"landslide_class": 5.0}, 0.122), ({"tsunami_m": 4.0}, 0.122),
])
def test_deduction_by_hazard(changes, share):
    assert cut(**changes)["share"] == share


def test_hazards_do_not_add_up():
    assert cut(flood_river_m=1.5, sinking_cm_yr=9.0, flood_coast_m=1.0)["share"] == 0.122


def test_survey_outweighs_the_river_map():
    assert cut(flood_river_m=1.5, flood_survey=0.0)["share"] == 0


def test_low_ground_by_a_small_river_is_flagged_not_deducted():
    f = SAFE | {"dist_waterway_km": 0.1, "above_low_ground_m": 1.0}
    assert next(r for r in risk_report(f) if r["name"] == "River flood")["level"] == "medium"
    assert risk_deduction(risk_report(f))["share"] == 0


def test_missing_values_are_skipped():
    assert risk_report(dict.fromkeys(FEATURE_NAMES, math.nan)) == [] or risk_deduction(risk_report(dict.fromkeys(FEATURE_NAMES)))["share"] == 0


def test_no_hazard_is_counted_in_both_model_and_deduction():
    from hargawajar.model.common import FEATURES
    assert not set(FEATURES) & set(FEATURE_NAMES)
    assert "Volcano" not in DEDUCTIBLE and "Earthquake" not in DEDUCTIBLE
