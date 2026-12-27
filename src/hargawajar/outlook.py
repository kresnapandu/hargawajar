"""How the price may change over the next years, why, and how that compares with other places.

Learned from dated Pinhome ads (2020-2026): log price is compared between ads in the same district after removing
size, quality and access effects. The yearly change depends on the property type and on a growth score (new buildings,
population, night lights). `python -m hargawajar.outlook` fits it and writes data/model/outlook.json and
outlook_areas.parquet. The experiments behind it are in scripts/growth_effect.py.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache

import numpy as np
import pandas as pd

from .config import FEATURES_PARQUET, MODEL_DIR
from .geo.osm import haversine_km

TYPES = ["house", "apartment", "shophouse", "land"]
SCORE = ["built_growth_1km", "built_growth_3km", "count_growth_1km", "volume_growth_1km", "ntl_growth_2014_2024",
         "pop_cagr_2010_2020", "settled_after_2000"]
HEDONIC = ["bedrooms", "bathrooms", "floors", "electricity", "poi_total_1km", "dist_major_road_km", "dist_city_center_km",
           "bldg_count_1km", "ntl_2024", "pop_density", "rwi", "near_road_rank"]
HELD_OUT = 0.67          # in cities left out of the fit, real differences were 0.67 (+-0.47) of the predicted ones
PLACE_SD = 0.015         # real spread between cities that the score does not explain
FUTURE_SD = 0.023        # Bank Indonesia, 16 cities: how much a 5-year growth rate differs from the previous 5 years
INFLATION = 0.028        # BIS nominal vs real house price index, Indonesia, 2020Q3-2025Q3
OFFICIAL = 0.014         # same series: nominal new-house prices per year
Z80 = 1.2816


# ---------------------------------------------------------------- statistics

def load(listing_type="sale"):
    d = pd.read_parquet(FEATURES_PARQUET)
    d = d[d["source"].eq("pinhome") & d["listing_type"].eq(listing_type) & d["posted_at"].notna()].reset_index(drop=True)
    when = pd.to_datetime(d["posted_at"], utc=True, errors="coerce")
    d["t"] = (when - pd.Timestamp("2024-01-01", tz="UTC")).dt.days / 365.25
    d["y"] = np.log(d["price"])
    return d[d["t"].notna() & d["district"].notna()].reset_index(drop=True)


def controls(d):
    x = pd.DataFrame(index=d.index)
    for pt in d["property_type"].unique():
        m = d["property_type"].eq(pt).astype(float)
        x["is_" + pt] = m
        for c in ("land_area", "building_area"):
            v = np.log(d[c].where(d[c] > 0))
            x[f"{pt}_{c}"], x[f"{pt}_{c}2"], x[f"{pt}_{c}_na"] = m * v.fillna(v.median()), m * v.fillna(v.median()) ** 2, m * v.isna()
    for c in HEDONIC:
        v = d[c].clip(d[c].quantile(.01), d[c].quantile(.99))
        x[c], x[c + "_na"] = v.fillna(v.median()), v.isna().astype(float)
    for c in ("certificate", "furnishing", "x_condition", "x_road_access"):
        x = x.join(pd.get_dummies(d[c].fillna("none"), prefix=c, dtype=float))
    return x


def within(a, group):
    """Subtract the group mean."""
    a = pd.DataFrame(np.asarray(a, float))
    return (a - a.groupby(group).transform("mean")).to_numpy()


def ols(y, X, cluster):
    """Coefficients and cluster-robust standard errors."""
    keep = X.std(axis=0) > 1e-9
    b, se = np.full(X.shape[1], np.nan), np.full(X.shape[1], np.nan)
    X = X[:, keep]
    inv = np.linalg.pinv(X.T @ X)
    beta = inv @ X.T @ y
    score = pd.DataFrame(X * (y - X @ beta)[:, None]).groupby(cluster).sum().to_numpy()
    b[keep], se[keep] = beta, np.sqrt(np.diag(inv @ score.T @ score @ inv))
    return b, se


def residual(d):
    """District group, log price and time, the last two cleaned of district and hedonic effects."""
    g = pd.factorize(d["city"].astype(str) + "|" + d["district"].astype(str))[0]
    X, y, t = within(controls(d), g), within(d[["y"]], g)[:, 0], within(d[["t"]], g)[:, 0]
    r = np.column_stack([y, t]) - X @ (np.linalg.pinv(X) @ np.column_stack([y, t]))
    return g, r[:, 0], r[:, 1], np.abs(r[:, 0]) < 4 * r[:, 0].std()


def shrink(b, se):
    """Pull uncertain estimates towards their average: (mean, its se, spread between groups, shrunken values)."""
    w = 1 / se ** 2
    m = (w * b).sum() / w.sum()
    tau2 = max(0.0, ((w * (b - m) ** 2).sum() - (len(b) - 1)) / (w.sum() - (w ** 2).sum() / w.sum()))
    w = 1 / (se ** 2 + tau2)
    m = (w * b).sum() / w.sum()
    return m, 1 / np.sqrt(w.sum()), np.sqrt(tau2), m + tau2 / (tau2 + se ** 2) * (b - m)


# ---------------------------------------------------------------- fit

def growth_score(f, p: dict):
    """Standardised average of the growth traits; works on a dict (one place) or a table."""
    z = []
    for c in SCORE:
        s = p["traits"][c]
        v = pd.to_numeric(pd.Series(f[c]) if not isinstance(f, dict) else pd.Series([f.get(c)]), errors="coerce")
        z.append(((v.clip(s["low"], s["high"]) - s["mean"]) / s["sd"]).fillna(0).reset_index(drop=True))
    return ((sum(z) / len(z) - p["mean"]) / p["sd"]).to_numpy()


def fit() -> dict:
    d = load()
    g, y, t, ok = residual(d)
    d, g, y, t = d[ok].reset_index(drop=True), g[ok], y[ok], t[ok]
    p = {"traits": {}, "mean": 0.0, "sd": 1.0}
    for c in SCORE:
        v = d[c].clip(d[c].quantile(.01), d[c].quantile(.99))
        p["traits"][c] = {"low": float(v.min()), "high": float(v.max()), "mean": float(v.mean()), "sd": float(v.std())}
    raw = growth_score(d, p)
    p["mean"], p["sd"] = float(raw.mean()), float(raw.std())
    z = growth_score(d, p)
    rows = []
    for pt in TYPES:
        m = d["property_type"].eq(pt).to_numpy()
        gg = pd.factorize(g[m])[0]
        b, se = ols(within(y[m][:, None], gg)[:, 0], within(np.column_stack([t, t * z])[m], gg), gg)
        rows.append((*b, *se, int(m.sum())))
    base, score, base_se, score_se, n = map(np.array, zip(*rows))
    base_s, score_s = shrink(base, base_se)[3], shrink(score, score_se)[3]
    p["types"] = {pt: {"ads": int(n[i]), "rate": float(base_s[i]), "rate_se": float(base_se[i]),
                       "per_score": float(max(score_s[i], 0) * HELD_OUT), "per_score_se": float(score_se[i]),
                       "clear": bool(score[i] > 1.96 * score_se[i])} for i, pt in enumerate(TYPES)}
    return p


def areas(p: dict) -> pd.DataFrame:
    """One row per district and type: position, growth score and price level, for comparisons."""
    d = pd.read_parquet(FEATURES_PARQUET)
    d = d[d["source"].ne("znt") & d["listing_type"].eq("sale") & d["district"].notna()].reset_index(drop=True)
    d["score"] = growth_score(d, p)
    a = d.groupby(["province", "city", "district"]).agg(lat=("lat", "median"), lon=("lon", "median"), score=("score", "median"),
                                                        ads=("url", "size")).reset_index()
    m = d.groupby(["city", "district", "property_type"]).agg(n=("price", "size"), ppm2=("ppm2", "median")).unstack()
    m.columns = [f"{x}_{pt}" for x, pt in m.columns]
    a = a.merge(m.reset_index(), on=["city", "district"], how="left")
    return a[a["ads"] >= 3].reset_index(drop=True)


@lru_cache(maxsize=1)
def saved():
    f = MODEL_DIR / "outlook.json"
    return (json.loads(f.read_text(encoding="utf-8")), pd.read_parquet(MODEL_DIR / "outlook_areas.parquet")) if f.exists() else None


# ---------------------------------------------------------------- one property

def rate(p: dict, property_type: str, score: float) -> tuple[float, float]:
    """Expected yearly change and its standard deviation (everything that is uncertain about the future included)."""
    s = p["types"][property_type]
    z = float(np.clip(score, -2.5, 2.5))
    sd = math.sqrt(s["rate_se"] ** 2 + (z * s["per_score_se"] * HELD_OUT) ** 2 + PLACE_SD ** 2 + FUTURE_SD ** 2)
    return s["rate"] + z * s["per_score"], sd


def outlook(property_type: str, lat: float, lon: float, loc: dict, region: dict, mid: float, years: int = 5,
            asking: float | None = None, yearly_rent: float | None = None) -> dict | None:
    """Projection for one property that is for sale; None if the growth model has not been fitted."""
    if saved() is None:
        return None
    p, a = saved()
    score = float(growth_score(loc, p)[0])
    r, sd = rate(p, property_type, score)
    lo, hi = r - Z80 * sd, r + Z80 * sd
    paid = asking or mid
    start = min(mid, paid)     # a price below the estimate usually has a reason, so the gap is not counted as a gain
    path = [{"year": n, "low": start * (1 + lo) ** n, "mid": start * (1 + r) ** n, "high": start * (1 + hi) ** n} for n in range(years + 1)]
    rank = lambda v, x: float((v < x).mean())
    km = haversine_km(lat, lon, a["lat"].to_numpy(), a["lon"].to_numpy())
    # Other places with ads of the same type, so that prices can be compared; this district itself is left out.
    other = a.assign(km=km, rate=[rate(p, property_type, s)[0] for s in a["score"]])
    other = other[(other[f"n_{property_type}"] >= 5) & ~((other["city"] == region.get("city")) & (other["district"] == region.get("district")))]
    near = other[other["km"] <= 40]
    pick = lambda t: [{"district": x["district"], "city": x["city"], "km": float(x["km"]), "rate": float(x["rate"]), "score": float(x["score"]),
                       "ppm2": float(x[f"ppm2_{property_type}"]), "ads": int(x[f"n_{property_type}"])} for _, x in t.iterrows()]
    s = p["types"][property_type]
    reasons = []

    def add(text, up):
        reasons.append({"up": up, "text": text})

    def growth(key, what, period):
        v = loc.get(key)
        if v is None or not math.isfinite(v):
            return
        t = p["traits"][key]
        z = (v - t["mean"]) / t["sd"]
        word = "faster than" if z > 0.35 else "slower than" if z < -0.35 else "about the same as"
        add(f"{what} {'grew' if v >= 0 else 'fell'} {abs(math.expm1(v)):.1%} a year ({period}), {word} the average listing location ({math.expm1(t['mean']):.1%}).",
            True if z > 0.35 else False if z < -0.35 else None)

    growth("count_growth_1km", "The number of buildings within 1 km", "2016-2023")
    growth("built_growth_3km", "The built-up area within 3 km", "2016-2023")
    growth("pop_cagr_2010_2020", "The population", "2010-2020")
    growth("ntl_growth_2014_2024", "Night light, a sign of economic activity,", "2014-2024")
    v = loc.get("settled_after_2000")
    if v is not None and math.isfinite(v):
        add(f"{v:.0%} of the area was built up only after 2000" + (": a young area." if v > 0.15 else ", so most of it is long established." if
            loc.get("settled_share_2000", 0) > 0.6 else "."), True if v > 0.15 else None)
    end = path[-1]
    even = 0.0 if paid <= mid else (math.log(paid / mid) / math.log1p(r) if r > 0 else None)
    return {"years": years, "rate": r, "rate_low": lo, "rate_high": hi, "score": score, "path": path, "paid": paid, "start": start,
            "gain": end["mid"] / paid - 1, "gain_low": end["low"] / paid - 1, "gain_high": end["high"] / paid - 1,
            "break_even_years": even, "inflation": INFLATION, "official_rate": OFFICIAL,
            "typical_rate": s["rate"], "faster_than": rank(a["score"], score), "faster_than_near": rank(near["score"], score) if len(near) >= 5 else None,
            "near_count": int(len(near)), "score_matters": s["clear"], "ads": s["ads"], "reasons": reasons,
            "faster_places": pick(near[near["score"] > score + 0.3].nlargest(3, "score")),
            "slower_places": pick(near[near["score"] < score - 0.3].nsmallest(3, "score")),
            "rent_yield": yearly_rent / paid if yearly_rent else None, "yearly_rent": yearly_rent}


def build() -> str:
    p = fit()
    a = areas(p)
    a.to_parquet(MODEL_DIR / "outlook_areas.parquet", index=False)
    (MODEL_DIR / "outlook.json").write_text(json.dumps(p, indent=2), encoding="utf-8")
    saved.cache_clear()
    return "yearly price change: " + ", ".join(f"{k} {v['rate']:+.1%} ({v['per_score']:+.2%} per growth point)" for k, v in p["types"].items()) + f"; {len(a)} districts"


if __name__ == "__main__":
    print(build())
