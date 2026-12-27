"""Opportunity map, new projects and the web pages (made-up data; no model needed)."""
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import hargawajar.geo.projects as projects
import hargawajar.opportunity as op
import hargawajar.outlook as ol
from hargawajar.api import app

web = TestClient(app)


@pytest.fixture
def data(monkeypatch):
    row = {"province": "P", "city": "Kota C", "district": "D", "lat": -6.2, "lon": 106.8, "type": "house", "price": 1.23456e9, "price_low": 1e9,
           "price_high": 2e9, "rent": 4e7, "growth": .02, "growth_sd": .03, "score": .1, "risk": 0.0, "risk_why": "", "ads": 20, "rent_ads": 2}
    t = pd.DataFrame([row | {"rent_yield": None}, row | {"rent_yield": .032, "rent_ads": 9}, row | {"type": "land", "rent_yield": None}])
    p = {"types": {k: {"rate": .02, "rate_se": .004, "per_score": .01, "per_score_se": .004, "clear": k == "house"} for k in ol.TYPES}}
    monkeypatch.setattr(op, "table", lambda: t)
    monkeypatch.setattr(ol, "saved", lambda: (p, None))


def test_places_of_one_type(data):
    d = web.get("/api/opportunity/house").json()
    assert len(d["places"]) == 2 and d["growth_clear"] and 0.02 < d["growth_range"] < 0.06
    assert d["places"][0]["rent_yield"] is None and d["places"][1]["rent_yield"] == .032
    assert len(web.get("/api/opportunity/land").json()["places"]) == 1
    assert web.get("/api/opportunity/castle").status_code == 422


def test_missing_table_gives_a_clear_message(monkeypatch):
    monkeypatch.setattr(op, "table", lambda: None)
    assert web.get("/api/opportunity/house").status_code == 503


def test_pages_open():
    assert "Opportunity" in web.get("/opportunity").text and "/opportunity" in web.get("/").text


def test_buy_or_rent_endpoint():
    q = {"price": 1e9, "value": 1e9, "yearly_rent": 3e7, "growth": [-.02, .02, .05]}
    r = web.post("/api/buy-or-rent", json=q).json()
    assert r["verdict"] == "rent" and r["monthly"] == pytest.approx(8.26e6, rel=1e-2)
    assert web.post("/api/buy-or-rent", json=q | {"growth": [0, 9, 9]}).status_code == 422


def test_projects_near_a_point(monkeypatch):
    t = pd.DataFrame([("under construction", "Tol A", "toll road", -6.21, 106.8), ("under construction", "Tol A", "toll road", -6.22, 106.8),
                      ("planned", "MRT B", "MRT line", -6.2, 106.82), ("planned", "MRT C", "MRT line", -6.25, 106.8),
                      ("station", "Old", None, -6.2, 106.8)], columns=["status", "name", "kind", "lat", "lon"])
    monkeypatch.setattr(projects, "table", lambda: t)
    got = projects.near(-6.2, 106.8)
    assert [x["name"] for x in got] == ["Tol A", "MRT B"] and got[0]["km"] == pytest.approx(1.1, abs=.05)
