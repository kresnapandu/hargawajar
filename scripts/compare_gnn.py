"""Report LightGBM vs GNN vs their blend, on exactly the same test folds."""
import numpy as np
import pandas as pd

from hargawajar.model.evaluate import load, oof


def report():
    d, _ = load()
    y = np.log(d.price.to_numpy())
    for how in ("random", "spatial"):
        P = oof(how)
        P["blend"] = (P["lgbm"] + P["gnn"]) / 2
        ape = {m: abs(np.expm1(p[:, 1] - y)) for m, p in P.items()}
        groups = {f"{lt}/all": d.listing_type == lt for lt in ("sale", "rent")}
        groups |= {f"{lt}/{pt}": (d.listing_type == lt) & (d.property_type == pt)
                   for lt in ("sale", "rent") for pt in ("house", "apartment", "shophouse", "land")}
        groups |= {"Pinhome only": d.source == "pinhome", "other portals": d.source != "pinhome"}
        print(f"\n== {how} test (median error % | within ±20%)")
        print(pd.DataFrame({g: {"n": int(m.sum())} | {k: f"{np.median(a[m]) * 100:.1f} | {(a[m] <= .2).mean() * 100:.0f}" for k, a in ape.items()}
                            for g, m in groups.items()}).T.to_string())
        # confidence interval of the blend - lgbm difference
        rng = np.random.default_rng(0)
        diff = []
        for _ in range(300):
            i = rng.integers(0, len(y), len(y))
            diff.append(np.median(ape["blend"][i]) - np.median(ape["lgbm"][i]))
        print("blend - lgbm difference (% points):", np.round(np.quantile(diff, [.025, .5, .975]) * 100, 2))


if __name__ == "__main__":
    report()
