"""Do prices rise faster where people increase faster than buildings? Usage: python scripts/supply_demand.py <sale|rent>

Needs data/analysis/districts.parquet (scripts/supply_demand_build.py). Dated Pinhome ads 2020-2026, compared within the same
district after removing size and quality effects; the yearly change may differ with growth of people (P) and buildings (B).
Theory says P > 0 and B < 0 when both are in the model. Standard errors are clustered by district. Association, not proof.
"""
import sys

import numpy as np
import pandas as pd

from hargawajar.config import DATA
from hargawajar.outlook import load, ols, residual, within

TYPES = ["house", "land", "shophouse", "apartment"]


def rates():
    a = pd.read_parquet(DATA / "analysis/districts.parquet")
    lg = lambda x, y, n: np.log(x.where(x > 0) / y.where(y > 0)) / n * 100
    mean = lambda k, *y: sum(a[f"{k}_{i}"] for i in y) / len(y)
    a["P_worldpop"] = lg(mean("wp", 2022, 2023), mean("wp", 2015, 2016, 2017), 6.5)
    a["P_worldpop_old"] = lg(a.old_2020, a.old_2010, 10)
    a["P_moves"] = (a.reg_jml_datang - a.reg_jml_pindah) / a.reg_jumlah_penduduk * 100      # official net arrivals, % of people
    a["P_early"] = lg(mean("wp", 2019, 2020), mean("wp", 2015, 2016), 4)
    for k in ("count", "built", "volume"):
        a[f"B_{k}"] = lg(mean(k, 2022, 2023), mean(k, 2016, 2017), 6)
    a["B_count_from2018"] = lg(mean("count", 2022, 2023), mean("count", 2018, 2019), 4)
    a["B_early"] = lg(mean("count", 2019, 2020), mean("count", 2016, 2017), 3)
    a["built_now"] = mean("built", 2022, 2023)
    a["families_per_building"] = np.log(a.reg_jumlah_kk / a.count_2020.where(a.count_2020 > 0))
    a["density"] = np.log(a.wp_2020 / a.area_km2)
    a.loc[~a.cover.between(.8, 2.5), [c for c in a if c.startswith("B_")] + ["built_now", "families_per_building"]] = np.nan
    return a.replace([np.inf, -np.inf], np.nan)


def z(v):
    v = v.clip(v.quantile(.01), v.quantile(.99))
    return ((v - v.mean()) / v.std())


def prepare(lt):
    a = rates()
    d = load(lt).merge(a[["city", "district", "district_code"]], on=["city", "district"])
    d["name"] = d.city + " / " + d.district
    d["district"] = d.district_code
    d["city"] = d.district_code.str[:5]
    keep = [c for c in a if c.startswith(("P_", "B_"))] + ["built_now", "families_per_building", "density"]
    d = d.merge(a.drop_duplicates("district_code")[["district_code"] + keep], on="district_code")
    g, y, t, ok = residual(d)
    return a, d[ok].reset_index(drop=True), y[ok], t[ok]


def fit(d, y, t, cols, m=None, cluster="district", bytype=True):
    """Yearly change (points per standard deviation) for several district traits together."""
    m = d[cols].notna().all(axis=1).to_numpy() & (True if m is None else m)
    e = d[m]; g = pd.factorize(e.district)[0]
    Z = np.column_stack([z(e[c]) for c in cols])
    ty = [e.property_type.eq(k).to_numpy(float) for k in TYPES[1:] if e.property_type.eq(k).any()] if bytype else []
    X = np.column_stack([t[m]] + [t[m] * Z[:, i] for i in range(Z.shape[1])] + [t[m] * k for k in ty])
    b, se = ols(within(y[m][:, None], g)[:, 0], within(X, g), pd.factorize(e[cluster])[0])
    k = len(cols)
    return b[1:k + 1] * 100, se[1:k + 1] * 100, int(m.sum()), len(set(g))


def rate(d, y, t, m):
    g = pd.factorize(d.district[m])[0]
    b, se = ols(within(y[m][:, None], g)[:, 0], within(t[m][:, None], g), g)
    return b[0] * 100, 1.96 * se[0] * 100, int(m.sum()), len(set(g))


def main(lt):
    a, d, y, t = prepare(lt)
    d["far"] = np.log(d.dist_city_center_km.clip(lower=.1))
    d["level"] = np.log(d.groupby("district").ppm2.transform("median"))
    if lt == "sale":
        u = a.drop_duplicates("district_code")
        cols = [c for c in u if c.startswith(("P_", "B_"))] + ["families_per_building"]
        print("medians, % a year:\n", u[cols].describe().loc[["count", "25%", "50%", "75%"]].T.round(2).to_string())
        print("rank correlation between districts:\n", u[cols].corr("spearman").round(2).to_string())
    print(f"\n===== {lt}: {len(d)} ads in {d.district.nunique()} districts")
    rows = []

    def show(name, cols, **k):
        b, se, n, nd = fit(d, y, t, cols, **k)
        print(f"  {name:42} n={n:5} d={nd:4} " + "  ".join(f"{c}: {x:+.2f} ±{1.96*s:.2f}" for c, x, s in zip(cols, b, se)), flush=True)
        rows.extend({"listing": lt, "model": name, "trait": c, "points": x, "half95": 1.96 * s, "ads": n, "districts": nd} for c, x, s in zip(cols, b, se))

    print("P and B together (points per year for one standard deviation)")
    for p in ("P_worldpop", "P_worldpop_old", "P_moves"):
        for b in ("B_count", "B_built", "B_volume", "B_count_from2018"):
            show(f"{p} + {b}", [p, b])
    d["PxB"] = z(d.P_worldpop) * z(d.B_count); show("with interaction", ["P_worldpop", "B_count", "PxB"])
    for p in ("P_worldpop", "P_moves"):
        show(f"{p}: plus centre, price, density", [p, "B_count", "far", "level", "density"])
    show("cluster by city", ["P_worldpop", "B_count"], cluster="city"); show("cluster by city, moves", ["P_moves", "B_count"], cluster="city")
    for k in ("house", "land", "shophouse", "apartment"):
        for p in ("P_worldpop", "P_moves"):
            show(f"{k}, {p}", [p, "B_count"], m=d.property_type.eq(k).to_numpy(), bytype=False)
    half = np.random.default_rng(1).permutation(d.city.nunique())[pd.factorize(d.city)[0]] % 2
    for n, m in (("cities half A", half == 0), ("cities half B", half == 1), ("ads before 2024", (d.t < 0).to_numpy()), ("ads from 2024", (d.t >= 0).to_numpy()),
                 ("greater Jakarta", d.city.str[:2].isin(["31"]).to_numpy() | d.city.isin(["32.01", "32.16", "32.71", "32.75", "32.76", "36.03", "36.71", "36.74"]).to_numpy())):
        show(n, ["P_worldpop", "B_count"], m=m); show(n + ", moves", ["P_moves", "B_count"], m=m)
    show("growth known before the ads (to 2020)", ["P_early", "B_early"])
    show("crowded homes, little land left", ["families_per_building", "built_now"])
    show("people growth x land left", ["P_worldpop", "built_now", "B_count"])
    pd.DataFrame(rows).to_csv(DATA / f"analysis/supply_demand_{lt}.csv", index=False)

    out = []
    for p in ("P_worldpop", "P_moves"):
        print(f"four groups, split at the median district, {p} and B_count")
        u = d.drop_duplicates("district"); P, B = d[p] > u[p].median(), d.B_count > u.B_count.median(); ok = (d[p].notna() & d.B_count.notna())
        for kind, mk in (("all", np.ones(len(d), bool)), ("house", d.property_type.eq("house").to_numpy()), ("land", d.property_type.eq("land").to_numpy())):
            for n, m in (("people fast, buildings slow", P & ~B), ("people fast, buildings fast", P & B), ("people slow, buildings slow", ~P & ~B), ("people slow, buildings fast", ~P & B)):
                m = (m & ok).to_numpy() & mk; r = rate(d, y, t, m)
                out.append((lt, p, kind, n, *r)); print(f"  {kind:6}{n:30} {r[0]:+6.2f} ±{r[1]:.2f}  ads={r[2]} districts={r[3]}")
    d["gap"] = z(d.P_worldpop) - z(d.B_count); d["gap2"] = z(d.P_moves) - z(d.B_count)
    for gap in ("gap", "gap2"):
        v = d[gap]; q = pd.qcut(v, 5, labels=False)
        for k in range(5):
            r = rate(d, y, t, (q == k).to_numpy()); out.append((lt, gap, "all", f"fifth {k+1}", *r)); print(f"  {gap} fifth {k+1}: {r[0]:+.2f} ±{r[1]:.2f} ads={r[2]}")
    pd.DataFrame(out, columns=["listing", "people", "type", "group", "rate", "half95", "ads", "districts"]).to_csv(DATA / f"analysis/supply_demand_groups_{lt}.csv", index=False)


if __name__ == "__main__":
    main(sys.argv[1])
