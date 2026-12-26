"""Cross-validation of LightGBM and the GNN on exactly the same folds.

"random": plain KFold. "spatial": whole 0.1 degree cells (~11 km) are held out, imitating places
that have no listings nearby yet.

  python -m hargawajar.model.evaluate <lgbm|gnn> <random|spatial>   -> data/oof_<model>_<fold>.parquet
"""
from __future__ import annotations

import subprocess
import sys

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold, KFold

from ..config import DATA, FEATURES_PARQUET
from .common import CATEGORICAL, NB_FEATURES, QUANTILES, design, neighbor_features, source_kind

COLS = ["p10", "p50", "p90"]


def load():
    d = pd.read_parquet(FEATURES_PARQUET)
    d["source_kind"] = source_kind(d)
    znt = (d["source"] == "znt").to_numpy()
    return d[~znt].reset_index(drop=True), d[znt].reset_index(drop=True)


def folds(d, how):
    if how == "random":
        return list(KFold(5, shuffle=True, random_state=0).split(d))
    g = (d["lat"] * 10).round().astype(int).astype(str) + "_" + (d["lon"] * 10).round().astype(int).astype(str)
    return list(GroupKFold(5, shuffle=True, random_state=0).split(d, groups=g))


def lgbm(tr, te, znt, cats):
    from .train import _fit, _weights
    out = pd.DataFrame(index=te.index, columns=COLS, dtype=float)
    for lt in ("sale", "rent"):
        a = tr[tr.listing_type == lt].reset_index(drop=True)
        b = te[te.listing_type == lt].copy()
        a[NB_FEATURES] = neighbor_features(a, a, leave_one_out=True)
        b[NB_FEATURES] = neighbor_features(a, b, leave_one_out=False)
        if lt == "sale":
            z = znt.copy()
            z[NB_FEATURES] = neighbor_features(a, z, leave_one_out=False)
            a = pd.concat([a, z], ignore_index=True)
        X, Xt = design(a, cats), design(b, cats)
        for c, q in zip(COLS, QUANTILES):
            out.loc[b.index, c] = _fit(X, np.log(a.price), q, _weights(a)).predict(Xt)
    return out.to_numpy()


def run(model, how):
    d, znt = load()
    cats = {c: sorted(pd.concat([d, znt])[c].dropna().unique().tolist()) for c in CATEGORICAL}
    oof = np.full((len(d), 3), np.nan)
    for k, (tr, te) in enumerate(folds(d, how)):
        if model == "lgbm":
            oof[te] = lgbm(d.iloc[tr], d.iloc[te], znt, cats)
        else:
            import torch
            from .gnn import GNN
            torch.set_num_threads(4)
            ref = pd.concat([d.iloc[tr], znt], ignore_index=True)
            oof[te] = GNN(seed=k).fit(ref, log=print).predict_log_price(d.iloc[te])
        print(f"{model}/{how} fold {k + 1}: MdAPE {np.median(abs(np.expm1(oof[te, 1] - np.log(d.price.iloc[te])))):.4f}", flush=True)
    pd.DataFrame(oof, columns=COLS).to_parquet(DATA / f"oof_{model}_{how}.parquet")


def oof(how: str, fresh: bool = False) -> dict[str, np.ndarray]:
    """Cross-validated predictions of both models; recomputed if older than the feature table or `fresh`.

    Changes to model code are not detected automatically: use `hargawajar train --fresh`.
    """
    path = {m: DATA / f"oof_{m}_{how}.parquet" for m in ("lgbm", "gnn")}
    stale = [m for m, p in path.items()
             if fresh or not p.exists() or p.stat().st_mtime < FEATURES_PARQUET.stat().st_mtime]
    jobs = [subprocess.Popen([sys.executable, "-m", "hargawajar.model.evaluate", m, how]) for m in stale]
    if any([j.wait() for j in jobs]):
        raise RuntimeError(f"cross-validation failed: {stale} / {how}")
    return {m: pd.read_parquet(p).to_numpy() for m, p in path.items()}


if __name__ == "__main__":
    run(*sys.argv[1:3])
