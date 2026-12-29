"""Which location traits go with a HIGH price, and which with a FAST-RISING price?

Usage: python scripts/price_drivers.py level <house|land|shophouse|apartment>
       python scripts/price_drivers.py growth <sale|rent>
       python scripts/price_drivers.py groups <house|land|shophouse|apartment>
Level: % price difference between a place at the 75th and one at the 25th percentile of a trait, same city, same size and
building traits; `alone`, and `adjusted` for centrality, density and wealth. Growth: extra % per year for the same step.
Standard errors are clustered by district. Everything here is association, not proof of cause.
"""
import sys

import numpy as np
import pandas as pd

from hargawajar.config import DATA, FEATURES_PARQUET
from hargawajar.outlook import growth_score, load, ols, residual, saved, within

OUT = DATA / "analysis"
DIST = ["dist_city_center_km", "dist_toll_km", "dist_station_km", "dist_mall_km", "dist_supermarket_km", "dist_market_km",
        "dist_university_km", "dist_school_km", "dist_hospital_km", "dist_bank_km", "dist_major_road_km", "dist_airport_km",
        "dist_industry_km", "dist_landfill_km", "dist_cemetery_km", "dist_powerline_km", "dist_rail_km", "dist_coast_km"]
COUNT = ["n_food_1km", "n_retail_1km", "n_school_1km", "n_bank_1km", "n_office_1km", "poi_total_1km", "bldg_count_1km"]
PLAIN = ["pop_density", "built_frac_1km", "height_idx_1km", "rwi", "ntl_2024", "settled_share_1985", "settled_after_2000", "elevation_m",
         "flood_river_m", "flood_coast_2050", "wet_share", "sinking_cm_yr", "quake_pga"]
GROWTH = ["built_growth_1km", "built_growth_3km", "count_growth_1km", "volume_growth_1km", "pop_cagr_2010_2020", "pop_cagr_2000_2020",
          "ntl_growth_2014_2024", "built_accel_1km"]
BASE = ["dist_city_center_km", "pop_density", "rwi", "ntl_2024"]
GROUPS = {"access and distance to places": DIST[:12] + ["dist_rail_km", "dist_arterial_km", "near_road_rank", "near_road_dist_km",
                                                       "road_points_500m", "major_road_points_1km"],
          "shops, food, offices nearby": COUNT[:6] + ["n_food_3km", "n_retail_3km", "n_school_3km", "n_bank_3km", "n_office_3km"],
          "density of people and buildings": ["pop_density", "pop_density_area", "built_frac_1km", "built_frac_3km", "bldg_count_1km", "height_idx_1km"],
          "wealth and activity": ["rwi", "ntl_2024", "min_wage"],
          "growth of the area": GROWTH + ["built_slope_1km", "settled_after_2000"],
          "hazards and nuisances": ["flood_river_m", "flood_river_often", "flood_coast_m", "flood_coast_2050", "wet_share", "elevation_m", "slope_deg",
                                    "landslide_class", "quake_pga", "volcano_km", "tsunami_m", "sinking_cm_yr"] + DIST[12:16] + ["dist_quarry_km", "dist_waterway_km"]}
HOUSE = ["land_area", "building_area", "bedrooms", "bathrooms", "floors", "electricity"]
CATS = ["certificate", "furnishing", "x_condition", "x_road_access"]


def trait(d, c):
    """Trait on a sensible scale (log for distances and counts), and the 25th -> 75th percentile step."""
    v = d[c].astype(float)
    v = np.log(v.clip(lower=0.1)) if c in DIST else np.log1p(v) if c in COUNT + ["pop_density"] else v
    v = v.clip(v.quantile(.01), v.quantile(.99))
    return v.fillna(v.median()), float(v.quantile(.75) - v.quantile(.25))


def listings(pt):
    d = pd.read_parquet(FEATURES_PARQUET)
    d = d[d.source.ne("znt") & d.listing_type.eq("sale") & d.property_type.eq(pt) & d.district.notna()].reset_index(drop=True)
    y = np.log(d.price)
    x = pd.DataFrame(index=d.index)
    for c in HOUSE:
        v = np.log(d[c].where(d[c] > 0))
        x[c], x[c + "2"], x[c + "_na"] = v.fillna(v.median()), v.fillna(v.median()) ** 2, v.isna().astype(float)
    for c in ("x_farmland", "x_premium", "x_beachfront", "x_subsidised", "x_leasehold", "x_pool", "x_in_cluster"):
        x[c] = d[c].astype(float)
    for c in CATS + ["posted_year", "source"]:
        x = x.join(pd.get_dummies(d[c].astype(str), prefix=c, dtype=float))
    r = np.log(d.ppm2)
    ok = (r - r.groupby(d.city).transform("median")).abs() < 2.5
    return d[ok].reset_index(drop=True), y[ok].to_numpy(), x[ok].fillna(0).reset_index(drop=True)


def level(pt):
    d, y, x = listings(pt)
    g, cl = pd.factorize(d.city)[0], pd.factorize(d.city + "|" + d.district)[0]
    yw, xw = within(y[:, None], g), within(x, g)
    q, _ = np.linalg.qr(xw[:, xw.std(0) > 1e-9])
    clean = lambda a: a - q @ (q.T @ a)
    yr = clean(yw)[:, 0]
    base = {c: clean(within(trait(d, c)[0].to_frame(), g))[:, 0] for c in BASE}
    rows = []
    for c in DIST + COUNT + PLAIN + GROWTH:
        v, step = trait(d, c)
        if step <= 0:                                # mostly zeros (hazards): compare "has it" with "has none"
            v = (d[c].fillna(0) > 0).astype(float); step = 1.0
            if not 0.01 < v.mean() < 0.99:
                continue
        r = clean(within(v.to_frame(), g))[:, 0]
        row = {"type": pt, "trait": c, "n": len(d), "p25": d[c].quantile(.25), "p75": d[c].quantile(.75)}
        for name, X in (("alone", r[:, None]), ("adjusted", np.column_stack([r] + [b for k, b in base.items() if k != c]))):
            b, se = ols(yr, X, cl)
            row |= {name: np.expm1(b[0] * step) * 100, name + "_lo": np.expm1((b[0] - 1.96 * se[0]) * step) * 100,
                    name + "_hi": np.expm1((b[0] + 1.96 * se[0]) * step) * 100, name + "_t": b[0] / se[0]}
        rows.append(row)
    t = pd.DataFrame(rows)
    t.to_csv(OUT / f"level_{pt}.csv", index=False)
    print(t.reindex(t.adjusted.abs().sort_values(ascending=False).index).drop(columns=["type"]).round(2).to_string(index=False))


def groups(pt):
    """How much worse do predictions for unseen areas get without a group of traits? (median % error, spatial folds)"""
    import lightgbm as lgb
    d, y, x = listings(pt)
    block = pd.factorize((d.lat // 0.1).astype(str) + (d.lon // 0.1).astype(str))[0]
    allf = [c for v in GROUPS.values() for c in dict.fromkeys(v)]
    err = {}
    sets = {"size and building only": [], "everything": allf} | {f"without {k}": [c for c in allf if c not in v] for k, v in GROUPS.items()} \
        | {f"only {k}": list(dict.fromkeys(v)) for k, v in GROUPS.items()}
    for name, cols in sets.items():
        X = pd.concat([x, d[list(dict.fromkeys(cols))].astype(float)], axis=1)
        X.columns = [f"f{i}" for i in range(X.shape[1])]
        p = np.zeros(len(d))
        for seed in range(2):
            fold = np.random.default_rng(seed).permutation(block.max() + 1)[block] % 5
            for k in range(5):
                m = lgb.LGBMRegressor(objective="l1", n_estimators=350, learning_rate=0.05, num_leaves=31, subsample=0.8, subsample_freq=1,
                                      colsample_bytree=0.5, min_child_samples=20, n_jobs=2, verbose=-1, random_state=seed)
                m.fit(X[fold != k], y[fold != k]); p[fold == k] += m.predict(X[fold == k]) / 2
        err[name] = np.abs(np.expm1(p - y))
    rng = np.random.default_rng(0); nb = block.max() + 1
    where = [np.flatnonzero(block == b) for b in range(nb)]
    boots = [np.concatenate([where[b] for b in rng.integers(0, nb, nb)]) for _ in range(300)]
    full = err["everything"]
    print(f"{pt}: n={len(d)}")
    out = []
    for k, e in err.items():
        dlt = [np.median(e[i]) - np.median(full[i]) for i in boots]
        out.append({"type": pt, "set": k, "error": np.median(e) * 100, "vs_all": (np.median(e) - np.median(full)) * 100,
                    "lo": np.percentile(dlt, 2.5) * 100, "hi": np.percentile(dlt, 97.5) * 100})
    out = pd.DataFrame(out); out.to_csv(OUT / f"groups_{pt}.csv", index=False); print(out.round(2).to_string(index=False))


def growth(lt):
    d = load(lt); g, y, t, ok = residual(d)
    d, g, y, t = d[ok].reset_index(drop=True), g[ok], y[ok], t[ok]
    city = pd.factorize(d.city)[0]; half = np.random.default_rng(1).permutation(city.max() + 1)[city] % 2
    masks = {"all": np.ones(len(d), bool), "half_a": half == 0, "half_b": half == 1, "house": d.property_type.eq("house").to_numpy(),
             "not_house": d.property_type.ne("house").to_numpy(), "before_2024": (d.t < 0).to_numpy(), "from_2024": (d.t >= 0).to_numpy()}
    rows = []
    for c in DIST + COUNT + PLAIN + GROWTH:
        v, step = trait(d, c)
        if step <= 0:
            v = (d[c].fillna(0) > 0).astype(float); step = 1.0
            if not 0.02 < v.mean() < 0.98:
                continue
        z = ((v - v.mean()) / step).to_numpy(); row = {"listing": lt, "trait": c, "n": len(d)}
        for k, m in masks.items():
            gg = pd.factorize(g[m])[0]
            b, se = ols(within(y[m][:, None], gg)[:, 0], within(np.column_stack([t, t * z])[m], gg), gg)
            row[k], row[k + "_se"] = b[1] * 100, se[1] * 100
        rows.append(row)
    r = pd.DataFrame(rows); r["t"] = r["all"] / r.all_se
    from scipy.stats import false_discovery_control, norm
    r["fdr"] = false_discovery_control(2 * norm.sf(r.t.abs())); r.to_csv(OUT / f"growth_{lt}.csv", index=False)
    print(r.sort_values("t", key=abs, ascending=False)[["trait", "all", "all_se", "t", "fdr", "half_a", "half_b", "house", "not_house", "before_2024", "from_2024"]].round(2).to_string(index=False))
    s = growth_score(d, saved()[0]); q = pd.qcut(s, 5, labels=False); rows = []
    for name, m0 in (("all", masks["all"]), ("house", masks["house"]), ("not_house", masks["not_house"])):
        for k in range(5):
            m = m0 & (q == k); gg = pd.factorize(g[m])[0]
            b, se = ols(within(y[m][:, None], gg)[:, 0], within(t[m][:, None], gg), gg)
            e = d[m]; rows.append({"listing": lt, "set": name, "growth_fifth": k + 1, "ads": int(m.sum()), "rate": b[0] * 100, "se": se[0] * 100,
                                   "buildings_per_year": np.expm1(e.count_growth_1km.median()) * 100, "built_3km_per_year": np.expm1(e.built_growth_3km.median()) * 100,
                                   "km_to_centre": e.dist_city_center_km.median(), "ppm2_million": e.ppm2.median() / 1e6})
    f = pd.DataFrame(rows); f.to_csv(OUT / f"fifths_{lt}.csv", index=False); print(f.round(2).to_string(index=False))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    {"level": level, "growth": growth, "groups": groups}[sys.argv[1]](sys.argv[2])
