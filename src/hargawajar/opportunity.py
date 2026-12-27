"""Where might buying make sense? One comparable home, shop or plot valued in every district with enough ads.

The same reference property is valued everywhere (sale and rent), so districts differ by location and not by what happens to be
on offer. `python -m hargawajar.opportunity` writes data/model/opportunity.parquet; the /opportunity page shows it.
"""
from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
import pandas as pd

from .config import FEATURES_PARQUET, MODEL_DIR
from .geo.risk import risk_deduction, risk_report

TABLE = MODEL_DIR / "opportunity.parquet"
MIN_ADS = 5
REFERENCE = {
    "house": {"land_area": 100.0, "building_area": 80.0, "bedrooms": 3.0, "bathrooms": 2.0, "floors": 1.0},
    "apartment": {"building_area": 36.0, "bedrooms": 2.0, "bathrooms": 1.0},
    "shophouse": {"land_area": 75.0, "building_area": 150.0, "floors": 2.0, "bathrooms": 2.0},
    "land": {"land_area": 200.0},
}
ABOUT = {"house": "house, 100 m² land, 80 m² building, 3 bedrooms", "apartment": "2-bedroom apartment, 36 m²",
         "shophouse": "2-floor shophouse, 75 m² land, 150 m² building", "land": "plot of 200 m²"}
OWN = ["land_area", "building_area", "bedrooms", "bathrooms", "floors", "electricity", "certificate", "furnishing"]


def places() -> pd.DataFrame:
    """One typical ad per district: the one closest to the middle of all its ads; it supplies the location features."""
    d = pd.read_parquet(FEATURES_PARQUET)
    d = d[d["source"].ne("znt") & d["district"].notna()].reset_index(drop=True)
    g = d.groupby(["city", "district"])
    off = np.hypot(d["lat"] - g["lat"].transform("median"), d["lon"] - g["lon"].transform("median"))
    p = d.loc[off.groupby([d["city"], d["district"]]).idxmin()].reset_index(drop=True)
    n = d.groupby(["city", "district", "property_type", "listing_type"]).size().unstack(["property_type", "listing_type"], fill_value=0)
    n.columns = [f"n_{a}_{b}" for a, b in n.columns]
    return p.merge(n.reset_index(), on=["city", "district"], how="left")


def build() -> str:
    from .attributes import X_FEATURES, for_prediction
    from .model.common import NB_FEATURES, neighbor_features
    from .model.predict import Valuer
    from .outlook import growth_score, rate, saved

    v, p, (params, _) = Valuer(), places(), saved()
    score = growth_score(p, params)
    cut = [risk_deduction(risk_report(r)) for r in p.to_dict("records")]
    out = []
    for kind, size in REFERENCE.items():
        rows = p.drop(columns=[c for c in OWN + X_FEATURES + NB_FEATURES + ["place_key", "source"] if c in p]).assign(
            **size, **for_prediction(), property_type=kind, posted_year=2026,
            area=size.get("building_area") if kind in ("apartment", "shophouse") else size["land_area"])
        for c in OWN:
            if c not in rows:
                rows[c] = None if c in ("certificate", "furnishing") else np.nan
        price = {}
        for lt in ("sale", "rent"):
            rows[NB_FEATURES] = neighbor_features(v.ref[lt], rows, leave_one_out=False)
            price[lt] = v.predict_rows(rows, lt)
        r = np.array([rate(params, kind, s) for s in score])
        t = p[["province", "city", "district", "lat", "lon"]].assign(
            type=kind, price=price["sale"][:, 1], price_low=price["sale"][:, 0], price_high=price["sale"][:, 2],
            rent=price["rent"][:, 1] if kind != "land" else np.nan, growth=r[:, 0], growth_sd=r[:, 1], score=score,
            risk=[c["share"] for c in cut], risk_why=[", ".join(c["because"]) for c in cut], ads=p[f"n_{kind}_sale"], rent_ads=p[f"n_{kind}_rent"])
        t["rent_yield"] = (t["rent"] / t["price"]).where(t["rent_ads"] >= MIN_ADS)      # rents need local ads too
        out.append(t[t["ads"] >= MIN_ADS])
    t = pd.concat(out, ignore_index=True)
    t.to_parquet(TABLE, index=False)
    table.cache_clear()
    return "opportunity map: " + ", ".join(f"{k} {n}" for k, n in t["type"].value_counts().items()) + " districts"


@lru_cache(maxsize=1)
def table() -> pd.DataFrame | None:
    return pd.read_parquet(TABLE) if TABLE.exists() else None


def for_type(kind: str) -> dict:
    t = table()
    if t is None:
        raise FileNotFoundError(TABLE)
    t = t[t["type"] == kind].drop(columns=["type", "price_low", "price_high", "rent_ads"]).round(
        {"lat": 4, "lon": 4, "price": -5, "rent": -4, "growth": 4, "growth_sd": 4, "score": 2, "risk": 3, "rent_yield": 4})
    from .outlook import Z80, rate, saved

    p = saved()[0]
    return {"about": ABOUT[kind], "growth_clear": p["types"][kind]["clear"], "growth_range": Z80 * rate(p, kind, 0.0)[1], "places": json.loads(t.to_json(orient="records"))}


if __name__ == "__main__":
    print(build())
