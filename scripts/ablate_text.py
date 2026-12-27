"""Cross-validated LightGBM error before and after the ad-text work: python scripts/ablate_text.py random|spatial

old   = data/backup_before_text/features.parquet
place = better positions and corrected land prices
name  = place + price level of the same estate or building
all   = name + farmland, premium finish, beachfront and subsidised flags
Errors are compared on ads whose price label did not change, so a corrected label cannot flatter the result.
"""
import sys

import numpy as np
import pandas as pd

from hargawajar.adtext import TEXT_FLAGS
from hargawajar.config import DATA
from hargawajar.model.common import CATEGORICAL, NB_FEATURES, design, neighbor_features, source_kind
from hargawajar.model.evaluate import folds, load
from hargawajar.model.train import _fit, _weights

how, NAMES, FLAGS = sys.argv[1], ["name_logppm2", "name_n"], [f"x_{k}" for k in TEXT_FLAGS]


def run(d, znt, parts, drop):
    cats = {c: sorted(pd.concat([d, znt])[c].dropna().unique().tolist()) for c in CATEGORICAL}
    p = np.full(len(d), np.nan)
    for tr, te in parts:
        for lt in ("sale", "rent"):
            a, b = d.iloc[tr], d.iloc[te]
            a, b = a[a.listing_type == lt].reset_index(drop=True), b[b.listing_type == lt].copy()
            a[NB_FEATURES], b[NB_FEATURES] = neighbor_features(a, a, leave_one_out=True), neighbor_features(a, b, leave_one_out=False)
            if lt == "sale":
                z = znt.copy()
                z[NB_FEATURES] = neighbor_features(a, z, leave_one_out=False)
                a = pd.concat([a, z], ignore_index=True)
            f = lambda x: design(x, cats).drop(columns=drop)
            p[b.index] = _fit(f(a), np.log(a.price), 0.5, _weights(a)).predict(f(b))
    return p


new, znt = load()
old = pd.read_parquet(DATA / "backup_before_text" / "features.parquet")
old["source_kind"] = source_kind(old)
oz, old = old[old.source == "znt"].reset_index(drop=True), old[old.source != "znt"].reset_index(drop=True)
# The same ad is always in the same fold, in both tables.
base = folds(new, how)
fold = pd.Series(-1, index=new.url)
for k, (_, te) in enumerate(base):
    fold.iloc[te] = k
rng = np.random.default_rng(0)
of = old.url.map(fold[~fold.index.duplicated()])
of = of.where(of.notna(), rng.integers(0, 5, len(old))).to_numpy(int)
oparts = [(np.flatnonzero(of != k), np.flatnonzero(of == k)) for k in range(5)]
e = pd.DataFrame(index=new.url)
for name, args in {"old": (old, oz, oparts, NAMES + FLAGS), "place": (new, znt, base, NAMES + FLAGS), "name": (new, znt, base, FLAGS), "all": (new, znt, base, [])}.items():
    d = args[0]
    s = pd.Series(np.abs(np.expm1(run(*args) - np.log(d.price.to_numpy()))), index=d.url)
    e[name] = s[~s.index.duplicated()].reindex(e.index).to_numpy()
    print(how, name, "done", flush=True)
info = new.set_index("url")
same = info.price.eq(old.drop_duplicates("url").set_index("url").price.reindex(info.index))
e, info = e[same.to_numpy()].dropna(), info[same.to_numpy()]
info = info.loc[~info.index.duplicated()].reindex(e.index)
print(how, "all", len(e), e.median().round(4).to_dict())
for k, g in e.groupby([info.listing_type, info.property_type]):
    print(how, k, len(g), g.median().round(4).to_dict())
print(how, "ads with a known estate", e[info.place_key.notna()].median().round(4).to_dict())
for a, b in (("old", "all"), ("place", "name"), ("name", "all")):
    x, y = e[a].to_numpy(), e[b].to_numpy()
    c = [np.median(y[i]) - np.median(x[i]) for i in (rng.integers(0, len(e), len(e)) for _ in range(300))]
    print(how, f"{a} -> {b}: change in median error, 95% interval", np.quantile(c, [.025, .975]).round(4))
