"""Rules for the two main answers (made-up numbers; no data files needed)."""
import pandas as pd
import pytest

import hargawajar.outlook as ol
from hargawajar.pricecheck import check_price, share_cheaper


def result(**k):
    comps = [{"price": 1e9 * f, "adjusted": 1e9 * f, "area": 120.0, "dist_km": 1.0} for f in (.8, .9, 1, 1.1, 1.2)]
    return {"low": 6e8, "mid": 1e9, "high": 1.6e9, "per_m2": 1e7, "area_basis": "land", "comps": comps, "confidence": "good",
            "property_type": "house", "neighbors": {"median_ppm2": 1e7}, "risk_deduction": {"share": 0, "because": []}} | k


def test_range_ends_are_the_10th_and_90th_percentile():
    assert [round(share_cheaper(p, 6e8, 1e9, 1.6e9), 3) for p in (6e8, 1e9, 1.6e9)] == [0.1, 0.5, 0.9]


@pytest.mark.parametrize("asking, verdict", [(1.7e9, "overpriced"), (1.4e9, "high"), (1e9, "normal"), (6.5e8, "low"), (5e8, "very_low")])
def test_verdict(asking, verdict):
    assert check_price(asking, result(), {})["verdict"] == verdict


def test_reasons_that_support_the_verdict_come_first():
    c = check_price(1.7e9, result(), {})
    assert c["reasons"][0]["supports"] == "too_high" and c["comps_cheaper"] == 5 and any("less" in r["text"] for r in c["reasons"])


def test_few_comparables_is_weak_evidence():
    assert check_price(1e9, result(comps=[]), {})["weak"]


@pytest.fixture
def model(monkeypatch):
    p = {"traits": {c: {"low": 0.0, "high": 0.1, "mean": 0.05, "sd": 0.02} for c in ol.SCORE}, "mean": 0.0, "sd": 1.0,
         "types": {"house": {"ads": 100, "rate": 0.02, "rate_se": 0.004, "per_score": 0.01, "per_score_se": 0.004, "clear": True}}}
    a = pd.DataFrame([{"province": "P", "city": "C", "district": f"D{i}", "lat": -6.2, "lon": 106.8, "score": s, "ads": 9,
                       "n_house": 9, "ppm2_house": 1e7} for i, s in enumerate((-2, -1, 0, 1, 2))])
    monkeypatch.setattr(ol, "saved", lambda: (p, a))
    return dict.fromkeys(ol.SCORE, 0.05), dict.fromkeys(ol.SCORE, 0.09)


def look(loc, **k):
    return ol.outlook("house", -6.2, 106.8, loc, {"city": "C", "district": "D2"}, 1e9, 5, **k)


def test_faster_developing_place_grows_faster(model):
    average, fast = model
    a, b = look(average), look(fast)
    assert a["rate"] == pytest.approx(0.02) and b["rate"] > a["rate"] and b["faster_than"] > a["faster_than"]
    assert a["path"][0]["mid"] == 1e9 and a["path"][5]["low"] < a["path"][5]["mid"] < a["path"][5]["high"]
    assert {x["district"] for x in a["faster_places"]} == {"D3", "D4"}


def test_paying_too_much_reduces_the_gain_but_a_bargain_is_not_counted(model):
    loc = model[0]
    fair, over, cheap = look(loc), look(loc, asking=1.5e9), look(loc, asking=5e8)
    assert over["gain"] < 0 < fair["gain"] and over["break_even_years"] > 10
    assert cheap["gain"] == pytest.approx(fair["gain"])
