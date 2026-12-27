"""Model feature definitions and neighbourhood price features (nearest neighbours)."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from ..attributes import X_CATEGORICAL, X_NUMERIC
from ..geo.features import FEATURE_NAMES as GEO_FEATURES
from ..geo.growth import FEATURE_NAMES as GROWTH_FEATURES
from ..geo.history import FEATURE_NAMES as HISTORY_FEATURES
from ..geo.socio import FEATURE_NAMES as SOCIO_FEATURES

QUANTILES = (0.1, 0.5, 0.9)
K_NEIGHBORS = 15
NB_FEATURES = ["nb_logppm2", "nb_dist_km", "nb_n5km", "name_logppm2", "name_n"]
NUMERIC = (
    ["land_area", "building_area", "bedrooms", "bathrooms", "floors", "electricity",
     "lat", "lon", "posted_year", "pop_density", "pop_density_area", "min_wage", "dist_city_center_km"]
    + list(GEO_FEATURES) + ["znt_point", "znt_area_med"] + list(GROWTH_FEATURES) + list(HISTORY_FEATURES) + list(SOCIO_FEATURES) + X_NUMERIC + NB_FEATURES
)
CATEGORICAL = ["property_type", "certificate", "furnishing", "province", "source_kind"] + X_CATEGORICAL
SYNTHETIC_SOURCES = {"znt"}  # assessed reference rows, not listings
FEATURES = NUMERIC + CATEGORICAL


def _xy(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Simple flat projection (km); good enough for neighbour search within tens of km."""
    return np.column_stack([lat * 111.0, lon * 111.0 * np.cos(np.radians(lat))])


def name_features(ref: pd.DataFrame, query: pd.DataFrame, *, leave_one_out: bool) -> pd.DataFrame:
    """Median log price/m2 of the ads of the same type in the same estate or building (`place_key`), and their number."""
    out = pd.DataFrame({"name_logppm2": np.nan, "name_n": 0.0}, index=query.index)
    if "place_key" not in ref or "place_key" not in query:
        return out
    cols = ["property_type", "city", "place_key"]
    r = ref[ref["place_key"].notna()]
    groups = {k: (g.index.to_numpy(), np.log(g["ppm2"].to_numpy(float))) for k, g in r.groupby(cols)}
    q = query[query["place_key"].notna()]
    for i, *k in q[cols].itertuples(name=None):
        hit = groups.get(tuple(k))
        if hit is None:
            continue
        v = hit[1][hit[0] != i] if leave_one_out else hit[1]
        if len(v):
            out.at[i, "name_logppm2"], out.at[i, "name_n"] = np.median(v), len(v)
    return out


def neighbor_features(ref: pd.DataFrame, query: pd.DataFrame, *, leave_one_out: bool) -> pd.DataFrame:
    """Median log price/m2 of the K nearest same-type listings in `ref`.

    `leave_one_out=True` is for when `query` is `ref` itself, so a listing's own price never
    becomes its own feature.
    """
    out = pd.DataFrame(np.nan, index=query.index, columns=NB_FEATURES)
    for ptype, q in query.groupby("property_type"):
        r = ref[ref["property_type"] == ptype]
        if len(r) < 5:
            continue
        tree = cKDTree(_xy(r["lat"].to_numpy(), r["lon"].to_numpy()))
        logp = np.log(r["ppm2"].to_numpy())
        k = min(K_NEIGHBORS + int(leave_one_out), len(r))
        dist, idx = tree.query(_xy(q["lat"].to_numpy(), q["lon"].to_numpy()), k=k)
        if leave_one_out:
            # Drop the listing itself (same row position in ref).
            own = r.index.get_indexer(q.index)
            keep = idx != own[:, None]
            first_drop = np.argmax(~keep, axis=1)
            none_dropped = keep.all(axis=1)
            first_drop[none_dropped] = k - 1
            keep[np.arange(len(q)), first_drop] = False
            dist = dist[keep].reshape(len(q), k - 1)
            idx = idx[keep].reshape(len(q), k - 1)
        out.loc[q.index, "nb_logppm2"] = np.median(logp[idx], axis=1)
        out.loc[q.index, "nb_dist_km"] = dist.mean(axis=1)
        out.loc[q.index, "nb_n5km"] = (dist <= 5.0).sum(axis=1)
    names = name_features(ref, query, leave_one_out=leave_one_out)
    out[names.columns] = names
    return out


def source_kind(df: pd.DataFrame) -> pd.Series:
    """'znt' for assessed reference rows, 'listing' for ads (and for predictions)."""
    src = df["source"] if "source" in df else pd.Series("listing", index=df.index)
    return src.where(src.isin(SYNTHETIC_SOURCES), "listing").fillna("listing")


def design(df: pd.DataFrame, categories: dict[str, list[str]]) -> pd.DataFrame:
    df = df.assign(source_kind=source_kind(df))
    X = pd.DataFrame(index=df.index)
    for c in NUMERIC:
        X[c] = pd.to_numeric(df[c], errors="coerce") if c in df else np.nan
    for c in CATEGORICAL:
        X[c] = pd.Categorical(df[c] if c in df else None, categories=categories[c])
    return X
