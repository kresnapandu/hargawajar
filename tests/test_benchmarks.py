import pytest

from hargawajar.benchmarks import benchmarks
from hargawajar.explain import template


def test_house_prices_follow_the_estimate():
    b = benchmarks("sale", "house", 1e9)
    assert b["direct_sale"]["mid"] == pytest.approx(0.88e9) and b["auction"]["mid"] == pytest.approx(0.38e9)
    for x in b.values():
        assert x["low"] < x["mid"] < x["high"]


def test_too_few_properties_gives_no_price():
    assert benchmarks("sale", "land", 1e9)["direct_sale"] == {"n": 4, "low": None, "mid": None, "high": None, "share": None}
    assert benchmarks("sale", "apartment", 1e9)["auction"]["mid"] is None


def test_rent_has_no_benchmark():
    assert benchmarks("rent", "house", 5e7) is None


@pytest.mark.parametrize("lt, pt, shown", [("sale", "house", True), ("sale", "land", False), ("rent", "house", False)])
def test_template_mentions_direct_sale_only_when_known(lt, pt, shown):
    r = {"listing_type": lt, "property_type": pt, "low": 5e8, "mid": 1e9, "high": 2e9, "confidence": "good", "drivers": [],
         "benchmarks": benchmarks(lt, pt, 1e9)}
    assert ("sold directly by banks" in template(r)) is shown
