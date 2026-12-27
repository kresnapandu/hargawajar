"""Compare model estimates with seized-asset prices (reserve, earlier and sold prices).

  python scripts/compare_seized.py sample OUT_DIR          choose the assets -> sample.parquet
  python scripts/compare_seized.py score  OUT_DIR I N      estimate part I of N (run the parts side by side)
  python scripts/compare_seized.py report OUT_DIR          ratios price / estimate

One row per property. Only assets located by their own pin or by village are used, except Bank Jatim, whose
catalogue gives the district only; it is reported separately like every other source.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from hargawajar.config import DATA

QUOTA = {"house": 500, "shophouse": 250, "land": 250, "apartment": 60}
SMALL = {"house": 300, "shophouse": 80, "land": 80, "apartment": 30}


def sample(out: Path) -> None:
    d = pd.read_parquet(DATA / "lake/gt_transactions/seized_assets.parquet")
    # A state lot has no building area; take it from the bank's record of the same property when there is one.
    known = d[d["building_area"].gt(0)].groupby("property_key")["building_area"].first()
    d["building_area"] = d["building_area"].fillna(d["property_key"].map(known))
    good = d["geo_precision"].isin(["pin", "village"]) | (d["source"].eq("jatim") & d["geo_precision"].eq("district"))
    d = d[good & d["property_type"].notna() & d["price_current"].ge(2e7) & ~d["n_items"].gt(1)]
    size = d["building_area"].fillna(d["land_area"]).where(d["property_type"].eq("apartment"), d["land_area"])
    d = d[size.between(15, 10_000)]
    sold = d[d["price_sold"].notna()].drop_duplicates("property_key")
    # Houses and shophouses without a building area cannot be judged fairly (kept only for sold lots).
    d = d[d["property_type"].isin(["land", "apartment"]) | d["building_area"].between(15, 5000)]
    d = d[~d["property_key"].isin(sold["property_key"])].drop_duplicates("property_key")
    parts = [sold.assign(group="sold")]
    for (src, pt), g in d.groupby(["source", "property_type"]):
        n = (QUOTA if src == "mandiri" else SMALL)[pt]
        parts.append(g.sample(min(n, len(g)), random_state=1).assign(group="advertised"))
    s = pd.concat(parts, ignore_index=True).sample(frac=1, random_state=2).reset_index(drop=True)
    s.to_parquet(out / "sample.parquet")
    print(len(s)), print(pd.crosstab([s["group"], s["source"]], s["property_type"]).to_string())


def score(out: Path, i: int, n: int) -> None:
    import torch
    torch.set_num_threads(1)
    from hargawajar.model.predict import get_valuer
    v, rows = get_valuer(), []
    done = pd.concat([pd.read_parquet(f) for f in out.glob("score_*.parquet")]) if list(out.glob("score_*.parquet")) else None
    s = pd.read_parquet(out / "sample.parquet").iloc[i::n]
    if done is not None:                                    # keep estimates from an earlier run
        s = s[~(s["source"] + s["asset_id"]).isin(done["source"] + done["asset_id"])]
    for r in s.itertuples():
        building = r.building_area if r.building_area > 0 else None
        if r.property_type == "apartment":
            building = building or r.land_area
        e = v.valuate(lat=r.lat, lon=r.lon, listing_type="sale", property_type=r.property_type,
                      land_area=None if r.property_type == "apartment" else r.land_area,
                      building_area=None if r.property_type == "land" else building)
        rows.append({"source": r.source, "asset_id": r.asset_id, "low": e["low"], "mid": e["mid"], "high": e["high"],
                     "confidence": e["confidence"], "listing_km": e["nearest_listing_km"]})
    if rows:
        tag = pd.Timestamp.now().strftime("%H%M%S")
        pd.DataFrame(rows).to_parquet(out / f"score_{i}_{tag}.parquet")
    print(f"part {i}: {len(rows)}", flush=True)


def line(r: pd.Series) -> dict:
    r = r.dropna().to_numpy()
    if len(r) < 8:
        return {"n": len(r)}
    b = np.median(np.random.default_rng(0).choice(r, (2000, len(r))), axis=1)
    q = np.quantile(r, [.25, .5, .75])
    return {"n": len(r), "median": q[1], "ci_low": np.quantile(b, .025), "ci_high": np.quantile(b, .975), "q25": q[0], "q75": q[2]}


def report(out: Path) -> None:
    s = pd.read_parquet(out / "sample.parquet")
    e = pd.concat([pd.read_parquet(f) for f in out.glob("score_*.parquet")]).drop_duplicates(["source", "asset_id"])
    d = s.merge(e, on=["source", "asset_id"])
    d = d[d["listing_km"] < 5]
    d["current"], d["first"], d["sold"] = (d[c] / d["mid"] for c in ("price_current", "price_first", "price_sold"))
    a = d[d["group"] == "advertised"]
    show = lambda x: print(pd.DataFrame(x).T.round(2).to_string(), "\n")
    print(f"{len(d)} assets with an ad within 5 km\n")
    show({("current", k): line(g["current"]) for k, g in a.groupby("source")} |
         {("current " + m, k): line(g["current"]) for (k, m), g in a.groupby(["source", "sale_method"])})
    show({(c, "all"): line(a[c]) for c in ("current", "first")} | {("sold", "all"): line(d["sold"])})
    show({(c, k): line(g[c]) for c in ("current", "first") for k, g in a.groupby("property_type")} |
         {("sold", k): line(g["sold"]) for k, g in d.groupby("property_type")})
    show({("current", k): line(g["current"]) for k, g in a.groupby("confidence")})
    # Sold lots: a house without a known building area is priced by the model as an average one, so show it apart.
    x = d[d["sold"].notna()].copy()
    x["complete"] = x["property_type"].isin(["land", "apartment"]) | x["building_area"].between(15, 5000)
    x["bid_vs_reserve"], x["reserve"] = x["price_sold"] / x["price_current"], x["current"]
    show({("sold", t, "size known" if k else "building unknown"): line(g["sold"]) for (t, k), g in x.groupby(["property_type", "complete"])} |
         {(c, "size known", ""): line(x.loc[x["complete"], c]) for c in ("sold", "reserve", "bid_vs_reserve")})
    print("rank correlation, price vs estimate:", round(a["price_current"].corr(a["mid"], method="spearman"), 3))
    print("share of current prices inside the model range:", round(a["price_current"].between(a["low"], a["high"]).mean(), 3))
    d.to_parquet(out / "compared.parquet")


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "score":
        score(folder, int(sys.argv[3]), int(sys.argv[4]))
    else:
        {"sample": sample, "report": report}[sys.argv[1]](folder)
