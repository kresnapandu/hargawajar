import json

import numpy as np
import pandas as pd
import pytest

from hargawajar import extract
from hargawajar.attributes import for_prediction, merge_extracted

GOOD = {
    "road_access": "2_cars", "condition": "renovated", "usage": "home", "certificate": "freehold",
    "furnishing": "semi", "road_width_m": 6, "frontage_m": 8, "land_area_m2": 120,
    "building_area_m2": None, "year_built": 2015, "bedrooms": 3, "floors": None,
    "corner_lot": True, "distressed": False, "in_cluster": True, "pool": False, "leasehold": False,
}


def test_schema_is_strict_and_complete():
    s = extract.SCHEMA
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(s["properties"]) == set(GOOD)


def test_parse_output_accepts_valid_and_drops_negative_numbers():
    d = extract.parse_output(json.dumps({**GOOD, "frontage_m": -3}))
    assert d["frontage_m"] is None and d["corner_lot"] is True


def test_parse_output_rejects_unknown_enum():
    with pytest.raises(ValueError):
        extract.parse_output(json.dumps({**GOOD, "road_access": "tol"}))


def test_request_params_use_structured_output_and_low_effort():
    p = extract._params("Title: x")
    assert p["model"] == "claude-haiku-5-5"
    assert p["output_config"]["format"]["schema"] is extract.SCHEMA
    assert p["output_config"]["effort"] == "low"


def test_listing_text_is_bounded():
    assert len(extract.listing_text("t", "x" * 10_000)) == extract.MAX_TEXT_CHARS


def test_merge_fills_missing_fields_and_adds_features():
    raw = pd.DataFrame({
        "url": ["a", "b"], "land_area": [np.nan, 90.0], "building_area": [70.0, np.nan],
        "bedrooms": [np.nan, 2.0], "floors": [np.nan, 1.0], "certificate": [None, "right_to_build"],
        "furnishing": [None, None], "posted_at": ["2025-01-01T00:00:00Z", "2024-05-01T00:00:00Z"],
    })
    out, stats = merge_extracted(raw, pd.DataFrame([{"url": "a", **GOOD}]))
    a, b = out.iloc[0], out.iloc[1]
    assert a["land_area"] == 120 and a["building_area"] == 70 and a["certificate"] == "freehold"
    assert a["furnishing"] == "semi_furnished" and a["x_road_access"] == "2_cars"
    assert a["x_building_age"] == 10 and a["x_corner_lot"] == 1.0
    assert b["x_road_access"] == "not_stated" and b["x_corner_lot"] == 0.0 and b["certificate"] == "right_to_build"
    assert stats["extracted"] == 1


def test_prediction_never_assumes_distressed_seller():
    f = for_prediction(road_access="main_road", corner_lot=True)
    assert f["x_distressed"] == 0.0 and f["x_corner_lot"] == 1.0 and f["x_condition"] == "not_stated"


def test_rules_extract_key_signals():
    from hargawajar.rules import extract as rules

    d = rules("Rumah Hook Siap Huni", "Butuh uang! LT 120 LB 90, 3 KT, 2 lantai, jalan 2 mobil, SHM, "
              "lebar muka 8 m, dibangun tahun 2015, dalam cluster one gate.", "house")
    assert d["road_access"] == "2_cars" and d["condition"] == "move_in_ready" and d["corner_lot"]
    assert d["distressed"] and d["in_cluster"] and d["certificate"] == "freehold"
    assert d["land_area_m2"] == 120 and d["building_area_m2"] == 90 and d["bedrooms"] == 3
    assert d["frontage_m"] == 8 and d["year_built"] == 2015 and d["floors"] == 2
    e = rules("Disewakan kamar kos", "Masuk gang, muat 1 motor", "house")
    assert e["usage"] == "boarding_rental" and e["road_access"] == "alley_motorbike" and not e["corner_lot"]
