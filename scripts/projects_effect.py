"""Did asking prices rise near new toll gates and stations after they opened?

Stacked difference-in-differences on dated Pinhome sale ads: ads within NEAR km of an opening against ads 5-12 km away, before
and after the opening, after removing size, quality and location differences. Opening dates come from the Indonesian and
English Wikipedia articles of each line. Usage: python scripts/projects_effect.py

Result 2026-12-27: within 3 km +4.2% (0.0 to +8.6; 25 openings), within 2 km +1.1% (-5.9 to +8.6), placebo +2.0% (-2.7 to +6.9).
Nearer is not stronger, the split by year is erratic, and ads near neighbouring stations are counted more than once, so the true
uncertainty is larger. Too weak to add to the projection.
"""
import numpy as np
import pandas as pd

from hargawajar.geo.osm import haversine_km
from hargawajar.geo.projects import openings
from hargawajar.outlook import controls, load, ols, within


def stack(d, ev, near, window=3.0):
    parts = []
    for e, (la, lo, when) in enumerate(ev[["lat", "lon", "date"]].itertuples(index=False)):
        km = haversine_km(la, lo, d["lat"].to_numpy(), d["lon"].to_numpy())
        t = d["t"].to_numpy() - (when - pd.Timestamp("2024-01-01")).days / 365.25
        # an ad close to another opening is not a clean comparison
        m = ((km <= near) | ((km >= 5) & (km <= 12) & (d["nearest_event_km"].to_numpy() > 4))) & (np.abs(t) <= window)
        parts.append(pd.DataFrame({"i": np.flatnonzero(m), "e": e, "near": km[m] <= near, "t": t[m]}))
    s = pd.concat(parts, ignore_index=True)
    n = s[s["near"]].assign(post=lambda x: x["t"] > 0).groupby(["e", "post"]).size().unstack(fill_value=0).reindex(columns=[False, True], fill_value=0)
    return s[s["e"].isin(n.index[(n >= 5).all(axis=1)])].reset_index(drop=True)


def effect(d, X0, ev, near, early=False):
    s = stack(d, ev, near)
    y, X = d["y"].to_numpy()[s["i"]], X0[s["i"]]
    zone = pd.factorize(s["e"].astype(str) + s["near"].astype(str))[0]
    when = pd.factorize(s["e"].astype(str) + "|" + np.floor(s["t"]).astype(int).astype(str))[0]
    D = [(s["near"] & (s["t"] > 0)).to_numpy(float)]
    if early:                                   # the two years before opening, when people already know about it
        D.append((s["near"] & (s["t"] <= 0) & (s["t"] > -2)).to_numpy(float))
    A = np.column_stack(D + [X, y])
    for _ in range(12):                         # remove both sets of fixed effects by alternating projections
        A = within(within(A, zone), when)
    b, se = ols(A[:, -1], A[:, :-1], s["e"].to_numpy())
    return b[:len(D)], se[:len(D)], s


def main():
    d = load()
    ev = openings()
    d["nearest_event_km"] = np.min([haversine_km(a, b, d["lat"].to_numpy(), d["lon"].to_numpy()) for a, b in ev[["lat", "lon"]].to_numpy()], axis=0)
    print(len(ev), "openings,", int((d["nearest_event_km"] <= 3).sum()), "dated sale ads within 3 km of one")
    X = controls(d)
    for c in ("dist_toll_km", "dist_station_km"):          # today's distances already contain the new gate or station
        X = X.drop(columns=[c], errors="ignore")
    X = X.to_numpy(float)
    X = (X - X.mean(0)) / np.where(X.std(0) > 1e-9, X.std(0), 1)
    show = lambda b, s: f"{np.expm1(b):+6.1%}  [{np.expm1(b - 1.96 * s):+.1%}, {np.expm1(b + 1.96 * s):+.1%}]"
    for kind, e in [("all", ev)] + list(ev.groupby("kind")):
        for near in (2, 3, 5):
            b, se, s = effect(d, X, e, near)
            print(f"{kind:8} within {near} km: {show(b[0], se[0])}  openings={s['e'].nunique()} ads near={int(s['near'].sum())}")
        b, se, _ = effect(d, X, e, 3, early=True)
        print(f"{kind:8} 3 km, split: after opening {show(b[0], se[0])}; two years before {show(b[1], se[1])}")
    late = ev.assign(date=ev["date"] - pd.Timedelta(days=int(1.5 * 365)))
    b, se, _ = effect(d[d["t"] < 10], X, late, 3)
    print("placebo, dates moved 18 months earlier, 3 km:", show(b[0], se[0]))


if __name__ == "__main__":
    main()
