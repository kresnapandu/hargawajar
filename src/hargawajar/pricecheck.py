"""Is an asking price too high? Position among similar ads, plus the comparable ads that support the answer."""
from __future__ import annotations

import math

Z90 = 1.2815515594600038
LEVELS = [(0.90, "overpriced"), (0.75, "high"), (0.25, "normal"), (0.10, "low"), (0.0, "very_low")]
OPTIONAL = {"certificate": "certificate", "condition": "building condition", "road_access": "road access",
            "furnishing": "furnishing", "year_built": "year built", "frontage_m": "frontage", "electricity": "electricity"}


def share_cheaper(price: float, low: float, mid: float, high: float) -> float:
    """Share of similar properties asking less than `price`. Checked on held-out ads: 90% really means 90%."""
    u = math.log(price / mid)
    s = (math.log(high / mid) if u > 0 else math.log(mid / low)) / Z90
    return 0.5 * (1 + math.erf(u / s / math.sqrt(2)))


def check_price(asking: float, result: dict, given: dict) -> dict:
    """`result` comes from Valuer.valuate; `given` holds the user's input."""
    p = share_cheaper(asking, result["low"], result["mid"], result["high"])
    verdict = next(name for limit, name in LEVELS if p >= limit)
    comps = [c for c in result["comps"] if c.get("adjusted")]
    cheaper = [c for c in comps if c["adjusted"] < asking]
    reasons = []

    def add(good, text):
        reasons.append({"supports": good, "text": text})

    gap = asking / result["mid"] - 1
    add("too_high" if gap > 0.05 else "too_low" if gap < -0.05 else "fair",
        f"The asking price is {abs(gap):.0%} {'above' if gap > 0 else 'below'} the estimate for this size, type and location.")
    if len(comps) >= 3:
        n, k = len(comps), len(cheaper)
        add("too_high" if k > n * 0.6 else "too_low" if k < n * 0.4 else "fair",
            f"{k} of the {n} most similar ads nearby are cheaper, after adjusting them to this size and location.")
    if len(comps) >= 3:                             # plain example: at least as big, close by, and cheaper
        area = result["mid"] / result["per_m2"]
        big = [c for c in comps if c["area"] >= area and c["price"] < asking and c["dist_km"] <= 5]
        if big and gap > 0:
            c = min(big, key=lambda c: c["price"])
            add("too_high", f"An ad {c['dist_km']:.1f} km away offers {c['area']:.0f} m² of {result['area_basis']}, at least as much, "
                            f"for {1 - c['price'] / asking:.0%} less.")
    med = result["neighbors"]["median_ppm2"]
    if med:
        own = asking * result["per_m2"] / result["mid"]
        d = own / med - 1
        add("too_high" if d > 0.15 else "too_low" if d < -0.15 else "fair",
            f"Price per m² of {result['area_basis']} is {abs(d):.0%} {'above' if d > 0 else 'below'} the median of the 15 nearest ads "
            "of this type (not adjusted for size).")
    cut = result["risk_deduction"]
    if cut["share"]:
        add("too_high", f"The location has a known hazard ({', '.join(cut['because']).lower()}) that ads hardly reflect.")
    missing = [label for k, label in OPTIONAL.items() if not given.get(k)
               and not (result["property_type"] == "land" and k in ("condition", "furnishing", "year_built", "electricity"))]
    side = {"overpriced": "too_high", "high": "too_high", "low": "too_low", "very_low": "too_low"}.get(verdict, "fair")
    reasons.sort(key=lambda r: r["supports"] != side)      # what supports the verdict comes first
    return {"asking": asking, "verdict": verdict, "gap": gap, "share_cheaper": p, "reasons": reasons,
            "comps_used": len(comps), "comps_cheaper": len(cheaper), "weak": result["confidence"] == "low" or len(comps) < 3,
            "unknown": missing}
