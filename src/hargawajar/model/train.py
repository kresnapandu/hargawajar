"""Train quantile models (P10/P50/P90) of log price: the average of LightGBM (per sale/rent) and a GNN."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..config import MODEL_DIR
from .common import CATEGORICAL, NB_FEATURES, QUANTILES, SYNTHETIC_SOURCES, design, neighbor_features

PARAMS = dict(
    n_estimators=500, learning_rate=0.04, num_leaves=31, min_child_samples=15,
    subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0, verbose=-1, n_jobs=4,
)
REF_COLS = ["url", "title", "listing_type", "property_type", "price", "ppm2", "area", "land_area",
            "building_area", "bedrooms", "province", "city", "district", "subdistrict",
            "lat", "lon", "city_lat", "city_lon", "posted_year", "floors", "bathrooms", "certificate",
            "x_condition", "x_road_access", "geo_precision", "cv_log", "place_key"]
COVERAGE = 0.8
GNN_WEIGHT = 0.5  # plain average; cross-validation is flat between 0.4 and 0.6
SYNTHETIC_WEIGHT = 0.3  # weight of a reference (ZNT) row relative to one listing


def _fit(X, y, alpha, weight=None):
    return lgb.LGBMRegressor(objective="quantile", alpha=alpha, **PARAMS).fit(X, y, sample_weight=weight)


def _weights(df: pd.DataFrame) -> np.ndarray:
    return np.where(df["source"].isin(SYNTHETIC_SOURCES), SYNTHETIC_WEIGHT, 1.0)


def _metrics(df: pd.DataFrame) -> dict:
    ape = (np.exp(df["p50"] - df["y"]) - 1).abs()
    return {
        "n": int(len(df)),
        "mdape": round(float(ape.median()), 4),
        "within_20pct": round(float((ape <= 0.2).mean()), 4),
        "coverage_p10_p90": round(float(((df["y"] >= df["p10"]) & (df["y"] <= df["p90"])).mean()), 4),
    }


def _calibrate(p: np.ndarray, df: pd.DataFrame, widen: float | None = None) -> tuple[pd.DataFrame, float]:
    """Conformal calibration (CQR): widen the range until it covers ~80% of held-out data."""
    out = pd.DataFrame(p, columns=["p10", "p50", "p90"], index=df.index)
    out["y"], out["property_type"] = np.log(df["price"]), df["property_type"]
    if widen is None:
        widen = float(np.quantile(np.maximum(out["p10"] - out["y"], out["y"] - out["p90"]), COVERAGE))
    out["p10"], out["p90"] = out["p10"] - widen, out["p90"] + widen
    return out, widen


def _by_segment(o: pd.DataFrame) -> dict:
    return {"all": _metrics(o)} | {pt: _metrics(g) for pt, g in o.groupby("property_type")}


def train(fresh: bool = False):
    """Cross-validate (two fold types), calibrate, then train LightGBM + GNN on all data."""
    from .evaluate import load, oof
    from .gnn import GNN

    data, znt = load()
    both = pd.concat([data, znt], ignore_index=True)
    categories = {c: sorted(both[c].dropna().unique().tolist()) if c in both else [] for c in CATEGORICAL}
    meta = {"trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "gnn_weight": GNN_WEIGHT,
            "categories": categories, "segments": {}, "segments_new_area": {}, "conformal": {}}

    cv = {how: oof(how, fresh) for how in ("random", "spatial")}
    for lt in ("sale", "rent"):
        rows = (data["listing_type"] == lt).to_numpy()
        df = data[rows].reset_index(drop=True)
        mix = {h: ((1 - GNN_WEIGHT) * p["lgbm"] + GNN_WEIGHT * p["gnn"])[rows] for h, p in cv.items()}
        o, widen = _calibrate(mix["random"], df)
        meta["conformal"][lt] = round(widen, 4)
        meta["segments"][lt] = _by_segment(o)
        meta["segments_new_area"][lt] = _by_segment(_calibrate(mix["spatial"], df, widen)[0])
        for name, m in meta["segments"][lt].items():
            b = meta["segments_new_area"][lt][name]
            yield (f"{lt}/{name}: n={m['n']} MdAPE={m['mdape']:.1%} within±20%={m['within_20pct']:.1%} "
                   f"coverage={m['coverage_p10_p90']:.1%} | new areas: MdAPE={b['mdape']:.1%} "
                   f"coverage={b['coverage_p10_p90']:.1%}")

        df[NB_FEATURES] = neighbor_features(df, df, leave_one_out=True)
        full = df
        if lt == "sale" and len(znt):
            extra = znt.copy()
            extra[NB_FEATURES] = neighbor_features(df, extra, leave_one_out=False)
            full = pd.concat([df, extra], ignore_index=True)
        X = design(full, categories)
        for q in QUANTILES:
            _fit(X, np.log(full["price"]), q, _weights(full)).booster_.save_model(
                str(MODEL_DIR / f"{lt}_q{int(q * 100)}.txt"))
        df["cv_log"] = mix["random"][:, 1]      # what the model said without having seen the ad itself
        df[[c for c in REF_COLS if c in df]].to_parquet(MODEL_DIR / f"{lt}_ref.parquet", index=False)

    yield f"training the GNN on {len(data)} listings + {len(znt)} ZNT zones"
    GNN().fit(both).save(MODEL_DIR / "gnn.pt")
    (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    from ..opportunity import build as build_opportunities
    from ..outlook import build
    yield build()
    yield build_opportunities()
    yield f"model saved to {MODEL_DIR}"
