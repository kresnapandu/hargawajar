"""Do the very fastest-growing places see much faster price rises? Is it growth itself or just being on the edge of town?
And does Bank Indonesia's official new-house index agree across cities? Usage: python scripts/growth_extremes.py"""
import numpy as np
import pandas as pd

from hargawajar.config import DATA, FEATURES_PARQUET
from hargawajar.outlook import growth_score, load, ols, residual, saved, within

for lt in ("sale", "rent"):
    d = load(lt); g, y, t, ok = residual(d)
    d, g, y, t = d[ok].reset_index(drop=True), g[ok], y[ok], t[ok]
    s = growth_score(d, saved()[0]); top = np.quantile(s, [.8, .9, .95])

    def rate(m):
        gg = pd.factorize(g[m])[0]
        b, se = ols(within(y[m][:, None], gg)[:, 0], within(t[m][:, None], gg), gg)
        return f"n={m.sum():5} districts={len(set(gg)):4} {b[0]*100:6.2f} +-{1.96*se[0]*100:.2f} %/yr"
    print("==", lt)
    for n, m in [("slowest 80%", s < top[0]), ("top 20%", s >= top[0]), ("top 10%", s >= top[1]), ("top 5%", s >= top[2])]:
        print(f"  {n:12}", rate(m))
    for pt in ("house", "land", "shophouse", "apartment"):
        m = d.property_type.eq(pt).to_numpy(); q = np.quantile(s[m], [1 / 3, 2 / 3])
        print(f"  {pt:10} slow third {rate(m & (s < q[0]))} | fast third {rate(m & (s >= q[1]))}")
    z = lambda v: ((v.clip(v.quantile(.01), v.quantile(.99)) - v.mean()) / v.std()).fillna(0).to_numpy()
    cols = {"growth score": (s - s.mean()) / s.std(), "far from centre": z(np.log(d.dist_city_center_km.clip(lower=.1))),
            "price level now": z(np.log(d.groupby(["city", "district"]).ppm2.transform("median"))), "density": z(np.log1p(d.pop_density))}
    b, se = ols(within(y[:, None], g)[:, 0], within(np.column_stack([t] + [t * v for v in cols.values()]), g), g)
    for k, bb, ss in zip(cols, b[1:], se[1:]):
        print(f"  together: {k:16} {bb*100:5.2f} +-{1.96*ss*100:.2f} points per SD")

print("== Bank Indonesia index, new houses, by city")
i = pd.read_csv(DATA / "lake/gt_transactions/bi_property_indices/shpr_index_spliced.csv")
i = i[i.segment.eq("TOTAL") & ~i.city.isin(["NASIONAL"])]
i["q"] = i.period.str[:4].astype(int) + (i.period.str[-1].astype(int) - 1) / 4
f = pd.read_parquet(FEATURES_PARQUET); f = f[f.source.ne("znt")]
name = {"JABODEBEK-BANTEN": "Jakarta|Bogor|Depok|Tangerang|Bekasi"}
rows = []
for c, v in i.groupby("city"):
    v = v.sort_values("q"); late = v[v.q >= 2016]
    if len(late) < 10:
        continue
    r = np.polyfit(late.q, np.log(late.index_value), 1)[0] * 100
    m = f[f.city.str.contains(name.get(c, c), case=False, regex=True)]
    if len(m) >= 20:
        rows.append((c, r, late.q.min(), len(m), *[m[k].median() * 100 for k in ("built_growth_3km", "count_growth_1km", "pop_cagr_2010_2020", "ntl_growth_2014_2024")]))
b = pd.DataFrame(rows, columns=["city", "price_yr", "from", "ads", "built", "count", "pop", "ntl"])
print(b.round(2).to_string(index=False)); print(b[["price_yr", "built", "count", "pop", "ntl"]].corr("spearman").price_yr.round(2).to_dict())
b.to_csv(DATA / "analysis/bank_indonesia_cities.csv", index=False)
