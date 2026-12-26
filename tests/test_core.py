import json

import numpy as np
import pandas as pd

from hargawajar.clean import clean
from hargawajar.geo.osm import Layer, _pack
from hargawajar.model.common import K_NEIGHBORS, neighbor_features
from hargawajar.reference import minimum_wage
from hargawajar.scrape import pinhome
from hargawajar.scrape.base import clean_text


def _page(detail: dict) -> str:
    return f'<html><script id="__UNIT_DETAIL__" type="application/json">{json.dumps(detail)}</script></html>'


def test_pinhome_sale_keeps_property_fields_and_drops_agent_contact():
    detail = {
        "buildingType": "building_type.house", "name": "Rumah A", "minPrice": 1_500_000_000,
        "description": "<p>Hub 0812-3456-7890 atau a@b.co</p>", "onMarket": True,
        "specs": {"surfaceArea": 120, "buildingArea": 90, "bedroom": 3, "restroom": 2,
                  "certificate": "property_certificate.shm"},
        "province": {"title": "Jawa Barat"}, "city": {"title": "Kota Bekasi", "coordinate": "(-6.23,106.97)"},
        "district": {"title": "Bekasi Utara", "coordinate": "(-6.2,107.0)"}, "subDistrict": {"title": "X"},
        "coordinate": [-6.2, 107.0],
        "listing": {"listingAgentDetail": {"phoneNumber": "628123", "email": "agen@x.co"}},
    }
    row = pinhome.parse("https://www.pinhome.id/dijual/rumah-sekunder/unit/a", _page(detail))
    assert row["price"] == 1_500_000_000 and row["land_area"] == 120 and row["certificate"] == "shm"
    assert row["geo_precision"] == "district"
    assert "0812" not in row["description"] and "@" not in row["description"]
    assert not any("628123" in str(v) or "agen@x.co" in str(v) for v in row.values())


def test_pinhome_rent_is_normalised_to_yearly():
    detail = {
        "buildingType": "building_type.ruko", "name": "Ruko", "price": 5_000_000,
        "rentPeriodType": "rent_period_type.monthly", "status": "unit_type_status.active",
        "specifications": [{"localeKey": "specifications.building_area", "value": "64"}],
        "location": {"province": {"title": "Banten"}, "city": {"title": "Kota Tangerang", "coordinate": ""},
                     "district": {"title": "Cipondoh", "coordinate": "(-6.19,106.68)"},
                     "subDistrict": {"title": ""}, "coordinate": ""},
    }
    row = pinhome.parse("https://www.pinhome.id/disewa/ruko-sekunder/unit/r", _page(detail))
    assert row["listing_type"] == "rent" and row["price"] == 60_000_000 and row["building_area"] == 64


def test_classify_url_ignores_unused_segments():
    assert pinhome.classify_url("https://www.pinhome.id/dijual/tanah-komersial-sekunder/unit/x") == ("sale", "land")
    assert pinhome.classify_url("https://www.pinhome.id/kost/kamar/x") is None


def test_clean_text_strips_html():
    assert clean_text("<b>Halo</b>  dunia") == "Halo dunia"


def test_umr_prefers_city_then_province():
    assert minimum_wage("Jawa Barat", "Kota Bekasi") == (5999443.0, "city")
    assert minimum_wage("Jawa Barat", "Kab. Bandung") == (3972202.0, "city")
    assert minimum_wage("Jawa Barat", "Kab. Tidak Terdaftar") == (2317601.0, "province")
    assert minimum_wage("DKI Jakarta", "Kota Jakarta Selatan")[1] == "province"
    assert np.isnan(minimum_wage("Negeri Antah", "Kota Entah")[0])


def _listings(n=60, price=1e9):
    return pd.DataFrame({
        "listing_type": "sale", "property_type": "house", "province": "P", "district": "D",
        "price": price + np.arange(n) * 1e6, "land_area": 100.0, "building_area": 80.0,
        "lat": -6.2, "lon": 106.8, "rent_period": None,
    })


def test_clean_removes_outlier_and_duplicates():
    df = _listings()
    df = pd.concat([df, df.iloc[[0]], df.iloc[[1]].assign(price=9e11)], ignore_index=True)
    out, stats = clean(df)
    assert len(out) == 60 and out["price"].max() < 2e9
    assert stats["raw"] == 62


def test_clean_fixes_yearly_rent_labelled_monthly():
    base = pd.DataFrame({
        "listing_type": "rent", "property_type": "apartment", "province": "P",
        "district": [f"D{i}" for i in range(40)], "price": 60e6 + np.arange(40) * 1e5,
        "land_area": np.nan, "building_area": 40.0, "lat": -6.2, "lon": 106.8, "rent_period": "yearly",
    })
    wrong = base.iloc[[0]].assign(price=60e6 * 12, rent_period="monthly", district="Z")
    out, stats = clean(pd.concat([base, wrong], ignore_index=True))
    assert stats["rents_corrected_to_yearly"] == 1
    assert out.loc[out["district"] == "Z", "price"].iloc[0] == 60e6


def test_neighbor_feature_excludes_own_price():
    n = K_NEIGHBORS + 5
    df = pd.DataFrame({"property_type": "house", "lat": -6.2, "lon": 106.8, "ppm2": 10e6}, index=range(n))
    df.loc[0, "ppm2"] = 1e12  # row 0's absurd price must not affect its own feature
    loo = neighbor_features(df, df, leave_one_out=True)
    assert np.isclose(loo.loc[0, "nb_logppm2"], np.log(10e6))
    assert loo.loc[1, "nb_n5km"] == K_NEIGHBORS


def test_osm_layer_radius_query():
    lat = np.array([-6.2000, -6.2090, -6.5])
    lon = np.array([106.8000, 106.8000, 106.8])
    layer = Layer(**_pack(lat, lon, [1, 2, 3]))
    d, code = layer.near(-6.2, 106.8, 2.0)
    assert sorted(code.tolist()) == [1, 2]
    assert np.isclose(sorted(d)[1], 1.0, atol=0.02)
