"""Is the land result (people arriving fast, buildings growing slowly) real? And could the test have found an effect at all?
Usage: python scripts/supply_demand_checks.py"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from supply_demand import fit, ols, prepare, within, z   # noqa: E402

a, d, y, t = prepare("sale")
u = d.drop_duplicates("district_code").set_index("district_code")
d["far"] = np.log(d.dist_city_center_km.clip(lower=.1))


def contrast(m, target, base=None):
    """Extra yearly change of `target` districts against `base` (default: all others) within mask m."""
    use = m & (target | (base if base is not None else True)); g = pd.factorize(d.district[use])[0]
    X = within(np.column_stack([t[use], t[use] * target[use]]), g)
    b, se = ols(within(y[use][:, None], g)[:, 0], X, g)
    return b[1] * 100, 1.96 * se[1] * 100, int((use & target).sum())


types = {k: d.property_type.eq(k).to_numpy() for k in ("house", "land", "shophouse", "apartment")}; types["all"] = np.ones(len(d), bool)
print("target group minus all other districts, points per year")
for cut in (.4, .5, .6):
    for b in ("B_count", "B_built", "B_count_from2018"):
        tg = (d.P_moves > u.P_moves.quantile(cut)).to_numpy() & (d[b] < u[b].quantile(1 - cut)).to_numpy()
        print(f"  cut {cut} {b:17}", "  ".join(f"{k}: {r[0]:+.1f} ±{r[1]:.1f} ({r[2]})" for k, m in types.items() if (r := contrast(m, tg))), flush=True)
tg = ((d.P_moves > u.P_moves.median()) & (d.B_count < u.B_count.median())).to_numpy(); land = types["land"]
half = np.random.default_rng(1).permutation(d.city.nunique())[pd.factorize(d.city)[0]] % 2
size = d.land_area.fillna(0)
for n, m in {"cities half A": half == 0, "cities half B": half == 1, "ads before 2024": d.t < 0, "ads from 2024": d.t >= 0, "plots under 1000 m2": size.between(1, 1000), "plots from 1000 m2": size > 1000,
             "Java": d.district.str[:2].astype(int).between(31, 36), "outside Java": ~d.district.str[:2].astype(int).between(31, 36)}.items():
    r = contrast(land & np.asarray(m), tg); print(f"  land, {n:20} {r[0]:+.1f} ±{r[1]:.1f} (ads in group {r[2]})")

rng = np.random.default_rng(0); codes = u.index.to_numpy(); lab = pd.Series(tg, index=d.district).groupby(level=0).first().reindex(codes).to_numpy()
pos = pd.Series(np.arange(len(codes)), index=codes)[d.district].to_numpy()
real = {k: contrast(m, tg) for k, m in types.items()}
sim = {k: [] for k in types}
for _ in range(300):
    s = rng.permutation(lab)[pos]
    for k, m in types.items():
        r = contrast(m, s); sim[k].append(r[0] / r[1] * 1.96)
T = pd.DataFrame(sim).abs(); real_t = {k: abs(r[0] / r[1] * 1.96) for k, r in real.items()}
print("labels shuffled 300 times: chance of a result this strong", {k: round(float((T[k] >= real_t[k]).mean()), 3) for k in types},
      "| any of the 4 types at least as strong as land:", round(float((T[["house", "land", "shophouse", "apartment"]].max(axis=1) >= real_t["land"]).mean()), 3))

print("\nCould the test find an effect? fake effect added to the prices, houses and all types, P_moves + B_count")
zp, zb = z(d.P_moves).fillna(0).to_numpy(), z(d.B_count).fillna(0).to_numpy()
for size_ in (.5, 1, 2):
    b, se, *_ = fit(d, y + t * (zp - zb) * size_ / 100, t, ["P_moves", "B_count"])
    print(f"  added P +{size_}, B -{size_}: found P {b[0]:+.2f} ±{1.96*se[0]:.2f}, B {b[1]:+.2f} ±{1.96*se[1]:.2f}")

print("\ncrowded homes with controls"); d["level"] = np.log(d.groupby("district").ppm2.transform("median"))
for m, k in ((None, "all"), (types["house"], "house"), (land, "land"), (types["apartment"], "apartment")):
    c = ["families_per_building", "far", "level", "density", "P_moves", "B_count"]; b, se, n, nd = fit(d, y, t, c, m=m, bytype=m is None)
    print(f"  {k:10}", "  ".join(f"{x}: {v:+.2f} ±{1.96*s:.2f}" for x, v, s in zip(c, b, se)))
print("\nspread of district growth, 5th to 95th percentile"); r = a.drop_duplicates("district_code")
print(r[["P_worldpop", "P_worldpop_old", "P_moves", "B_count"]].quantile([.05, .95]).round(2).to_string())
print("within the same city, share of variance:", {c: round(float((r[c] - r.groupby(r.district_code.str[:5])[c].transform("mean")).var() / r[c].var()), 2) for c in ("P_worldpop", "P_worldpop_old", "P_moves", "B_count")})
