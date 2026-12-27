"""How much do hazards and nuisances move asking prices, other things equal?

Compares ads inside the same ~5.5 km cell (fixed effects), holding the property and its surroundings equal,
so a poor flood-prone district is not simply compared with a rich dry one. Standard errors are clustered by cell.
The result is an association in ASKING prices, not proof of cause.

  python scripts/risk_effect.py [precise|all]
"""
import sys

import numpy as np
import pandas as pd

from hargawajar.config import FEATURES_PARQUET

CELL = 0.05


def exposures(d: pd.DataFrame) -> pd.DataFrame:
    """Yes/no exposures with plain thresholds, plus two graded ones."""
    x = pd.DataFrame(index=d.index)
    x["river flood zone (100-year depth > 0.3 m)"] = d["flood_river_m"] > 0.3
    x["often flooded by rivers (10-year, > 20% of area)"] = d["flood_river_often"] > 0.2
    x["coastal flood zone (100-year depth > 0.1 m)"] = d["flood_coast_m"] > 0.1
    x["coastal flooding by 2050 (10-year, > 20%)"] = d["flood_coast_2050"] > 0.2
    x["land sometimes under water (> 5%)"] = d["wet_share"] > 0.05
    x["surveyed as flood prone"] = np.where(d["flood_survey"].isna(), np.nan, d["flood_survey"])
    x["surveyed flood 100 cm or deeper"] = np.where(d["flood_survey"].isna(), np.nan, d["flood_survey_cm"] >= 100)
    x["low spot (< 1 m above lowest ground nearby)"] = d["above_low_ground_m"] < 1
    x["low ground (< 3 m) within 200 m of any waterway"] = (d["above_low_ground_m"] < 3) & (d["dist_waterway_km"] < 0.2)
    x["steep (> 8 degrees)"] = d["slope_deg"] > 8
    x["landslide class high or very high"] = d["landslide_class"] >= 4
    x["ground sinking > 2 cm a year"] = d["sinking_cm_yr"] > 2
    x["tsunami run-up reaches the site"] = d["tsunami_m"] > 0
    x["active volcano within 15 km"] = d["volcano_km"] < 15
    for k, km in (("powerline", .1), ("landfill", 2), ("cemetery", .1), ("rail", .15), ("airport", 3), ("industry", .2),
                  ("quarry", 1), ("waterway", .1)):
        x[f"{k} within {km:g} km"] = d[f"dist_{k}_km"] < km
    return x.astype(float)


def controls(d: pd.DataFrame) -> pd.DataFrame:
    c = pd.DataFrame(index=d.index)
    for k in ("land_area", "building_area", "pop_density", "bldg_count_1km", "n_food_1km", "n_retail_1km", "n_office_1km"):
        c[k] = np.log1p(pd.to_numeric(d[k], errors="coerce"))
    for k in ("bedrooms", "bathrooms", "floors", "rwi", "ntl_2024", "built_frac_1km", "settled_share_2000", "dist_city_center_km",
              "dist_major_road_km", "dist_toll_km", "dist_station_km", "dist_mall_km", "dist_coast_km", "elevation_m", "near_road_rank"):
        c[k] = pd.to_numeric(d[k], errors="coerce")
    miss = c.isna().astype(float).add_suffix("_missing")
    c = pd.concat([c.fillna(c.median()), miss.loc[:, miss.nunique() > 1]], axis=1)
    c = pd.concat([c] + [c[[k]].mul((d["property_type"] == t).astype(float), axis=0).add_suffix(f"_{t}")
                         for t in ("land", "shophouse", "apartment") for k in ("land_area", "building_area")], axis=1)
    kind = d["listing_type"] + "_" + d["property_type"]
    cats = pd.DataFrame({"kind": kind, **{k: d[k].astype(str) for k in ("certificate", "x_condition", "x_road_access", "source", "furnishing")}})
    return pd.concat([c, pd.get_dummies(cats, dtype=float)], axis=1)


def fit(y, X, cell):
    """Least squares after removing cell means; cluster-robust standard errors."""
    code = pd.factorize(cell)[0]
    n = np.bincount(code).astype(float)
    centre = lambda a: a - (np.stack([np.bincount(code, a[:, j]) for j in range(a.shape[1])], 1) / n[:, None])[code]
    Xc, yc = centre(X), centre(y[:, None])[:, 0]
    keep = Xc.std(0) > 1e-8
    inv = np.linalg.pinv(Xc[:, keep].T @ Xc[:, keep])
    b = inv @ Xc[:, keep].T @ yc
    s = Xc[:, keep] * (yc - Xc[:, keep] @ b)[:, None]
    g = np.stack([np.bincount(code, s[:, j]) for j in range(s.shape[1])], 1)
    se = np.sqrt(np.diag(inv @ (g.T @ g) @ inv))
    out = np.full((X.shape[1], 2), np.nan)
    out[keep] = np.column_stack([b, se])
    return out


def main(which: str) -> None:
    d = pd.read_parquet(FEATURES_PARQUET)
    d = d[d["source"] != "znt"]
    if which == "precise":
        d = d[d["geo_precision"] == "listing"]
    d = d.reset_index(drop=True)
    cell = np.floor(d["lat"] / CELL).astype(int).astype(str) + "_" + np.floor(d["lon"] / CELL).astype(int).astype(str) + d["listing_type"]
    x, c = exposures(d), controls(d)
    y = np.log(d["price"]).to_numpy()
    rows = []
    claim = (d["title"].fillna("") + " " + d["description"].fillna("")).str.lower().str.contains(
        r"(?:bebas|tidak|anti|gak|nggak|tdk) (?:dari )?banjir")
    x["ad says 'flood free'"] = claim.astype(float)
    for k in x:                                     # one exposure at a time: many overlap
        m = x[k].notna().to_numpy()                 # surveys compare surveyed places only
        b, se = fit(y[m], np.column_stack([x[k][m], c.to_numpy(float)[m]]), cell[m])[0]
        rows.append((k, int(x[k].sum()), int(x[k][m].groupby(cell[m]).nunique().gt(1).sum()), b, se))
    r = pd.DataFrame(rows, columns=["exposure", "ads exposed", "cells with both", "b", "se"])
    r["effect %"] = (np.expm1(r["b"]) * 100).round(1)
    r["low %"], r["high %"] = (np.expm1(r["b"] - 1.96 * r["se"]) * 100).round(1), (np.expm1(r["b"] + 1.96 * r["se"]) * 100).round(1)
    print(f"{which}: {len(d)} ads, {cell.nunique()} cells")
    print(r.drop(columns=["b", "se"]).to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "precise")
