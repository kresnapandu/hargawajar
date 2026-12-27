"""How fast do asking prices rise, does it differ between places, and what goes with faster growth?

Dated Pinhome ads 2020-2026. log(price) is compared between ads in the same district (fixed effects) after
removing size, quality and access effects; the time slope is then allowed to differ by city or with a local trait.
Usage: python scripts/growth_effect.py
"""
import numpy as np
import pandas as pd

from hargawajar.outlook import load, ols, residual, shrink, within

TRAITS = ["built_growth_1km", "count_growth_1km", "volume_growth_1km", "built_growth_3km", "ntl_growth_2014_2024",
          "pop_cagr_2010_2020", "settled_after_2000", "built_frac_1km", "dist_city_center_km", "dist_toll_km", "dist_station_km",
          "rwi", "min_wage", "poi_total_1km"]


def city_slopes(d, y, t, min_ads=60):
    rows = []
    for c, i in d.groupby("city").indices.items():
        if len(i) >= min_ads and t[i].std() > 0.5:
            b, se = ols(y[i], t[i][:, None], pd.factorize(d["district"].iloc[i])[0])
            u = y[i] - t[i] * b[0]
            rows.append((c, len(i), b[0], max(se[0], np.sqrt((u ** 2).sum() / (len(i) - 2) / (t[i] ** 2).sum()))))
    return pd.DataFrame(rows, columns=["city", "ads", "slope", "se"])


def main():
    for lt in ("sale", "rent"):
        d = load(lt)
        g, y, t, ok = residual(d)
        d, g, y, t = d[ok].reset_index(drop=True), g[ok], y[ok], t[ok]
        print(f"\n=== {lt}: {len(d)} dated ads, asking price change per year (%)")
        for name, m in [("all", np.ones(len(d), bool)), ("no longer online", d.on_market.eq(0).to_numpy())] + \
                [(p, d.property_type.eq(p).to_numpy()) for p in d.property_type.unique()] + \
                [("2020-2023", (d.t < 0).to_numpy()), ("2024-2026", (d.t >= 0).to_numpy())]:
            yy, tt = within(y[m][:, None], g[m])[:, 0], within(t[m][:, None], g[m])[:, 0]
            b, se = ols(yy, tt[:, None], g[m])
            print(f"  {name:18} n={m.sum():6} {b[0]*100:6.2f}  [{(b[0]-1.96*se[0])*100:.2f}, {(b[0]+1.96*se[0])*100:.2f}]")
        s = city_slopes(d, y, t)
        m, mse, tau, sh = shrink(s.slope.to_numpy(), s.se.to_numpy())
        print(f"  cities={len(s)} mean {m*100:.2f} (se {mse*100:.2f}), true spread between cities sd={tau*100:.2f} points; shrunk {sh.min()*100:.1f} to {sh.max()*100:.1f}")
        print("  extra growth per year (points) when a trait is 1 standard deviation higher:")
        for c in TRAITS:
            z = d[c].clip(d[c].quantile(.01), d[c].quantile(.99)); z = ((z - z.mean()) / z.std()).fillna(0).to_numpy()
            X = within(np.column_stack([t, t * z]), g)
            b, se = ols(within(y[:, None], g)[:, 0], X, g)
            print(f"    {c:24} {b[1]*100:6.2f}  [{(b[1]-1.96*se[1])*100:.2f}, {(b[1]+1.96*se[1])*100:.2f}]{'  *' if abs(b[1])>1.96*se[1] else ''}")
        if lt == "sale":
            print(s.assign(shrunk=sh).sort_values("shrunk").round(3).to_string())


if __name__ == "__main__":
    main()
