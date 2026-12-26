"""Does the extra portal data help? LightGBM P50 trained with vs without the other portals.

  python scripts/compare_sources.py <random|spatial>   (uses data/oof_lgbm_<fold>.parquet as the "all portals" version)
"""
import sys

import numpy as np
import pandas as pd

from hargawajar.config import DATA
from hargawajar.model.evaluate import folds, load
from hargawajar.model.common import CATEGORICAL, NB_FEATURES, design, neighbor_features
from hargawajar.model.train import _fit, _weights

how = sys.argv[1]
d, znt = load()
y = np.log(d.price.to_numpy())
cats = {c: sorted(pd.concat([d, znt])[c].dropna().unique().tolist()) for c in CATEGORICAL}
pred = np.full(len(d), np.nan)
for tr, te in folds(d, how):
    for lt in ("jual", "sewa"):
        a = d.iloc[tr]
        a = a[(a.listing_type == lt) & (a.source == "pinhome")].reset_index(drop=True)
        b = d.iloc[te]
        b = b[b.listing_type == lt].copy()
        a[NB_FEATURES] = neighbor_features(a, a, leave_one_out=True)
        b[NB_FEATURES] = neighbor_features(a, b, leave_one_out=False)
        if lt == "jual":
            z = znt.copy()
            z[NB_FEATURES] = neighbor_features(a, z, leave_one_out=False)
            a = pd.concat([a, z], ignore_index=True)
        pred[b.index] = _fit(design(a, cats), np.log(a.price), 0.5, _weights(a)).predict(design(b, cats))
old = abs(np.expm1(pred - y))
new = abs(np.expm1(pd.read_parquet(DATA / f"oof_lgbm_{how}.parquet")["p50"].to_numpy() - y))
rng = np.random.default_rng(0)
for name, m in {"test on Pinhome": d.source == "pinhome", "test on other portals": d.source != "pinhome"}.items():
    o, n = old[m], new[m]
    boot = [np.median(n[i]) - np.median(o[i]) for i in (rng.integers(0, len(o), len(o)) for _ in range(300))]
    print(how, name, f"n={len(o)} Pinhome only {np.median(o):.1%} | all portals {np.median(n):.1%} | difference 95% CI",
          np.round(np.quantile(boot, [.025, .975]) * 100, 2))
