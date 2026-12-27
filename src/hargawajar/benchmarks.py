"""What seized property sold or was offered for, as a share of this model's estimate.

Measured on 2026-12-27 with scripts/compare_seized.py (quartiles of price / estimate, before any risk deduction).
Update these numbers after retraining the model. Sale prices only: there is no such data for rent.
"""
from __future__ import annotations

MIN_ASSETS = 15                       # fewer than this: say so instead of showing a price
# type: (properties, lower quartile, median, upper quartile)
DIRECT = {"house": (49, 0.65, 0.85, 1.18), "shophouse": (18, 0.70, 0.95, 1.09), "land": (4, 0.66, 0.82, 1.24),
          "apartment": (0, None, None, None)}          # asking prices of banks selling directly: CIMB Niaga, banks on Rumah123
AUCTION = {"house": (467, 0.25, 0.39, 0.57), "shophouse": (55, 0.25, 0.35, 0.49), "land": (59, 0.16, 0.35, 0.59),
           "apartment": (9, 0.43, 0.55, 0.71)}         # highest bids in state auctions


def benchmarks(listing_type: str, property_type: str, mid: float) -> dict | None:
    """{'direct_sale': {...}, 'auction': {...}}; prices are None where too few properties are known."""
    if listing_type != "sale":
        return None
    out = {}
    for name, table in (("direct_sale", DIRECT), ("auction", AUCTION)):
        n, *share = table[property_type]
        low, middle, high = [mid * s for s in share] if n >= MIN_ASSETS else (None, None, None)
        out[name] = {"n": n, "low": low, "mid": middle, "high": high, "share": share[1] if n >= MIN_ASSETS else None}
    return out
