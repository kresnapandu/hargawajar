import json

import numpy as np
import pandas as pd
import pytest

from hargawajar import extract
from hargawajar.attributes import for_prediction, merge_extracted

GOOD = {
    "road_access": "2_mobil", "condition": "renovasi", "usage": "hunian", "certificate": "shm",
    "furnishing": "semi", "road_width_m": 6, "frontage_m": 8, "land_area_m2": 120,
    "building_area_m2": None, "year_built": 2015, "bedrooms": 3, "floors": None,
    "hook": True, "distressed": False, "in_cluster": True, "pool": False, "leasehold": False,
}


def test_schema_is_strict_and_complete():
    s = extract.SCHEMA
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(s["properties"]) == set(GOOD)


def test_parse_output_accepts_valid_and_drops_negative_numbers():
    d = extract.parse_output(json.dumps({**GOOD, "frontage_m": -3}))
    assert d["frontage_m"] is None and d["hook"] is True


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
        "bedrooms": [np.nan, 2.0], "floors": [np.nan, 1.0], "certificate": [None, "hgb"],
        "furnishing": [None, None], "posted_at": ["2025-01-01T00:00:00Z", "2024-05-01T00:00:00Z"],
    })
    out, stats = merge_extracted(raw, pd.DataFrame([{"url": "a", **GOOD}]))
    a, b = out.iloc[0], out.iloc[1]
    assert a["land_area"] == 120 and a["building_area"] == 70 and a["certificate"] == "shm"
    assert a["furnishing"] == "semi_furnished" and a["x_road_access"] == "2_mobil"
    assert a["x_building_age"] == 10 and a["x_hook"] == 1.0
    assert b["x_road_access"] == "tidak_disebut" and b["x_hook"] == 0.0 and b["certificate"] == "hgb"
    assert stats["extracted"] == 1


def test_prediction_never_assumes_distressed_seller():
    f = for_prediction(road_access="jalan_raya", hook=True)
    assert f["x_distressed"] == 0.0 and f["x_hook"] == 1.0 and f["x_condition"] == "tidak_disebut"


def test_rules_extract_key_signals():
    from hargawajar.rules import extract as rules

    d = rules("Rumah Hook Siap Huni", "Butuh uang! LT 120 LB 90, 3 KT, 2 lantai, jalan 2 mobil, SHM, "
              "lebar muka 8 m, dibangun tahun 2015, dalam cluster one gate.", "rumah")
    assert d["road_access"] == "2_mobil" and d["condition"] == "siap_huni" and d["hook"]
    assert d["distressed"] and d["in_cluster"] and d["certificate"] == "shm"
    assert d["land_area_m2"] == 120 and d["building_area_m2"] == 90 and d["bedrooms"] == 3
    assert d["frontage_m"] == 8 and d["year_built"] == 2015 and d["floors"] == 2
    e = rules("Disewakan kamar kos", "Masuk gang, muat 1 motor", "rumah")
    assert e["usage"] == "kos_kontrakan" and e["road_access"] == "gang_motor" and not e["hook"]
