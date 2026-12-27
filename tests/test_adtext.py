"""Facts read from ad text (made-up ads; no data files needed)."""
import numpy as np
import pandas as pd
import pytest

import hargawajar.geo.names as names
from hargawajar.adtext import fix_unit_prices, flags, match_place, place_keys, unit_price
from hargawajar.model.common import name_features


@pytest.mark.parametrize("text, amount, per", [
    ("Harga 2,5 jt/m2 nego", 2.5e6, 1), ("hanya 500JT/ARE", 5e8, 100), ("Rp 1.200.000 / m²", 1.2e6, 1), ("1,85 Miliar per are", 1.85e9, 100),
    ("850 Ribu / meter", 8.5e5, 1)])
def test_unit_price(text, amount, per):
    assert unit_price(text) == (pytest.approx(amount), per)


@pytest.mark.parametrize("text", ["", "luas 500 m2", "3 km per jam", "Harga 2 M nego", "sewa 5 jt per bulan", "23.420/m2"])
def test_not_a_unit_price(text):
    assert unit_price(text) is None


def test_only_a_price_that_equals_the_unit_price_is_corrected():
    ad = {"property_type": "land", "listing_type": "sale", "title": "Tanah 500 juta/are", "description": None, "land_area": 1000.0}
    d = pd.DataFrame([ad | {"price": 5e8}, ad | {"price": 5e9}, ad | {"price": 5e8, "land_area": 100.0}, ad | {"price": 5e8, "property_type": "house"}])
    out, n = fix_unit_prices(d)
    assert n == 1 and out["price"].tolist() == [5e9, 5e9, 5e8, 5e8]


def test_a_view_of_rice_fields_is_not_farmland():
    assert flags("Tanah sawah produktif", None)["x_farmland"] == 1
    assert flags("Villa view sawah", "pemandangan sawah")["x_farmland"] == 0


def ads(title, lat, n, **k):
    return [{"title": title, "city": "C", "lat": lat + i * 1e-3, "lon": 106.8, "property_type": "apartment", "ppm2": 1e7, **k} for i in range(n)]


def test_place_keys_need_several_ads_close_together():
    d = pd.DataFrame(ads("Dijual Apartemen Kalibata City", -6.2, 4) + ads("Rumah Sinar Terang", -6.2, 1) + ads("Rumah Sinar Terang", -6.5, 1)
                     + ads("Rumah Sinar Terang", -6.9, 1) + ads("Apartemen Mutiara Biru", -6.3, 2))
    k = place_keys(d)
    assert k[:4].eq("kalibata city").all() and k[4:].isna().all()
    assert match_place("Apartemen Kalibata City Tower Damar", {"kalibata city"}) == "kalibata city"
    assert match_place("Somewhere", {"kalibata city"}) is None and match_place(None, set()) is None


def test_an_ad_never_sees_its_own_price():
    d = pd.DataFrame({"property_type": "apartment", "city": "C", "place_key": ["a", "a", "b", None], "ppm2": [1e7, 2e7, 5e7, 1e7]})
    f = name_features(d, d, leave_one_out=True)
    assert f["name_n"].tolist() == [1, 1, 0, 0]
    assert f["name_logppm2"][0] == pytest.approx(np.log(2e7)) and np.isnan(f["name_logppm2"][2])


def test_names_move_an_ad_only_to_one_clear_spot(monkeypatch):
    pos = np.array([[-6.21, 106.81], [-6.20, 106.80], [-6.25, 106.85], [-7.5, 110.0]])
    monkeypatch.setattr(names, "_index", lambda: (pos, {"estate": {"puri melati": (0, 1), "taman sari": (1, 3), "bukit jauh": (3, 4)}, "street": {}, "village": {}}))
    monkeypatch.setattr(names, "_admin", lambda: set())
    at = lambda t: names.find(t, None, -6.2, 106.8, 9.0)
    assert at("Dijual Rumah di Puri Melati Blok A")[:2] == (pytest.approx(-6.21), pytest.approx(106.81))
    assert at("Dijual Rumah di Taman Sari") is None        # two spots, 7 km apart
    assert at("Dijual Rumah di Bukit Jauh") is None        # another city
