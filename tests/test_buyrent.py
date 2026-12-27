import pytest

from hargawajar.buyrent import compare, installment, loan_left, report


def test_mortgage():
    assert installment(1200, 0.0, 10) == 10
    assert installment(800e6, 0.11, 20) == pytest.approx(8.2575e6, rel=1e-3)
    assert loan_left(100, 0.1, 10, 0) == pytest.approx(100) and loan_left(100, 0.1, 10, 10) == 0


def test_cash_without_growth_or_interest_adds_up():
    r = compare(1e9, 0, 0.0, 1, down=1.0, deposit=0.0)
    # taxes 46m + fees 10m + upkeep 11m + selling 45m are lost
    assert r["renter"] - r["buyer"] == pytest.approx(46e6 + 10e6 + 11e6 + 45e6)


def test_break_even_growth_makes_both_equal():
    r = report(1e9, 30e6, (-.02, .02, .05), 5)
    assert compare(1e9, 30e6, r["break_even_growth"], 5)["advantage"] == pytest.approx(0, abs=1e3)
    assert r["advantage_low"] < r["advantage"] < r["advantage_high"]


def test_verdicts():
    assert report(1e9, 10e6, (0, .01, .02))["verdict"] == "rent"
    assert report(1e9, 150e6, (.05, .06, .07), 10)["verdict"] == "buy"


def test_overpaying_makes_buying_worse():
    assert compare(1.5e9, 30e6, .02, value=1e9)["advantage"] < compare(1.5e9, 30e6, .02)["advantage"]
