"""Cross-validated LightGBM error without and with hazard/nuisance features: python scripts/ablate_risk.py random|spatial

Result 2026-12-27: no change (25.4% vs 25.3% random, 28.9% both in new areas), so the model does not use them."""
import sys

import numpy as np
import pandas as pd

from hargawajar.geo.risk import FEATURE_NAMES
from hargawajar.model import common
from hargawajar.model.common import CATEGORICAL, NB_FEATURES, design, neighbor_features
from hargawajar.model.evaluate import folds, load
from hargawajar.model.train import _fit, _weights

how = sys.argv[1]
d, znt = load()
cats = {c: sorted(pd.concat([d, znt])[c].dropna().unique().tolist()) for c in CATEGORICAL}
y = np.log(d["price"]).to_numpy()
err = {}
fold = folds(d, how)
for name, extra in (("without", []), ("with risk", FEATURE_NAMES)):
    p = np.full(len(d), np.nan)
    for tr, te in fold:
        for lt in ("sale", "rent"):
            a, b = d.iloc[tr], d.iloc[te]
            a = a[a.listing_type == lt].reset_index(drop=True)
            b = b[b.listing_type == lt].copy()
            a[NB_FEATURES], b[NB_FEATURES] = neighbor_features(a, a, leave_one_out=True), neighbor_features(a, b, leave_one_out=False)
            if lt == "sale":
                z = znt.copy()
                z[NB_FEATURES] = neighbor_features(a, z, leave_one_out=False)
                a = pd.concat([a, z], ignore_index=True)
            f = lambda x: pd.concat([design(x, cats).drop(columns=FEATURE_NAMES, errors="ignore"), x[extra]], axis=1)
            p[b.index] = _fit(f(a), np.log(a.price), 0.5, _weights(a)).predict(f(b))
    err[name] = np.abs(np.expm1(p - y))
e = pd.DataFrame(err)
print(how, "all", e.median().round(4).to_dict())
for k, g in e.groupby([d["listing_type"], d["property_type"]]):
    print(how, k, len(g), g.median().round(4).to_dict())
zone = (d["flood_river_m"] > 0.3) | (d["flood_coast_m"] > 0.1) | (d["sinking_cm_yr"] > 2)
print(how, "in hazard zones", int(zone.sum()), e[zone].median().round(4).to_dict())
diff = (e["with risk"] - e["without"]).to_numpy()
rng = np.random.default_rng(0)
idx = rng.integers(0, len(e), (400, len(e)))
b = [np.median(e["with risk"].to_numpy()[i]) - np.median(e["without"].to_numpy()[i]) for i in idx]
print(how, "change in median error, 95% interval", np.quantile(b, [.025, .975]).round(4))
