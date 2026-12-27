"""Property attributes extracted from descriptions (see rules.py and extract.py) as model features.

- Fills empty listing columns (area, bedrooms, floors, certificate, furnishing).
- Adds new features prefixed x_: road access, condition, usage, corner lot and so on.

At prediction time, values the user leaves blank count as "not_stated" or false,
and x_distressed is always 0: a fair price assumes a seller who is not under pressure.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

X_CATEGORICAL = ["x_road_access", "x_condition", "x_usage"]
X_NUMERIC = ["x_road_width_m", "x_frontage_m", "x_building_age", "x_corner_lot", "x_distressed",
             "x_in_cluster", "x_pool", "x_leasehold",
             "x_farmland", "x_premium", "x_beachfront", "x_subsidised"]   # the last four come from adtext.py
X_FEATURES = X_NUMERIC + X_CATEGORICAL
NOT_STATED = "not_stated"

_CERT = {"freehold": "freehold", "right_to_build": "right_to_build", "strata": "strata",
         "sale_deed": "other", "customary": "other", "presale_agreement": "other", "other": "other"}
_FURN = {"full": "furnished", "semi": "semi_furnished", "unfurnished": "non_furnished"}
_FILL = {"land_area": "land_area_m2", "building_area": "building_area_m2", "bedrooms": "bedrooms",
         "floors": "floors"}


def _age(year_built, ref_year) -> float:
    if year_built is None or pd.isna(year_built) or not (1900 <= year_built <= 2030):
        return float("nan")
    ref = ref_year if ref_year and not pd.isna(ref_year) else 2026
    return float(np.clip(ref - year_built, 0, 100))


def merge_extracted(raw: pd.DataFrame, extracted: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Merge extracted attributes into the raw listings (before cleaning)."""
    df = raw.copy()
    stats = {"extracted": 0}
    if extracted is None or extracted.empty:
        for c in X_CATEGORICAL:
            df[c] = NOT_STATED
        for c in X_NUMERIC:
            df[c] = np.nan if c in ("x_road_width_m", "x_frontage_m", "x_building_age") else 0.0
        return df, stats
    x = extracted.drop_duplicates("url").set_index("url")
    df = df.join(x.add_prefix("e_"), on="url")
    has = df["e_road_access"].notna()
    stats["extracted"] = int(has.sum())

    for col, src in _FILL.items():
        v = pd.to_numeric(df[f"e_{src}"], errors="coerce")
        v = v.where(v > 0)
        fill = df[col].isna() & v.notna()
        stats[f"filled_{col}"] = int(fill.sum())
        df.loc[fill, col] = v[fill]
    cert = df["e_certificate"].map(_CERT)
    fill = df["certificate"].isna() & cert.notna()
    stats["filled_certificate"] = int(fill.sum())
    df.loc[fill, "certificate"] = cert[fill]
    furn = df["e_furnishing"].map(_FURN)
    fill = df["furnishing"].isna() & furn.notna()
    stats["filled_furnishing"] = int(fill.sum())
    df.loc[fill, "furnishing"] = furn[fill]

    for c in ("road_access", "condition", "usage"):
        df[f"x_{c}"] = df[f"e_{c}"].fillna(NOT_STATED)
    for c in ("road_width_m", "frontage_m"):
        v = pd.to_numeric(df[f"e_{c}"], errors="coerce")
        df[f"x_{c}"] = v.where((v > 0) & (v < 60))
    year = pd.to_datetime(df["posted_at"], format="ISO8601", errors="coerce", utc=True).dt.year
    df["x_building_age"] = [_age(b, y) for b, y in zip(pd.to_numeric(df["e_year_built"], errors="coerce"), year)]
    for c in ("corner_lot", "distressed", "in_cluster", "pool", "leasehold"):
        df[f"x_{c}"] = df[f"e_{c}"].fillna(False).astype(float)
    return df.drop(columns=[c for c in df.columns if c.startswith("e_")]), stats


def defaults_for_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Fill defaults for rows without extracted attributes (e.g. ZNT reference rows)."""
    df = df.copy()
    for c in X_CATEGORICAL:
        df[c] = df[c].fillna(NOT_STATED) if c in df else NOT_STATED
    for c in X_NUMERIC:
        if c in ("x_road_width_m", "x_frontage_m", "x_building_age"):
            continue
        df[c] = df[c].fillna(0.0) if c in df else 0.0
    return df


def for_prediction(road_access=None, condition=None, usage=None, corner_lot=False, in_cluster=False,
                   pool=False, leasehold=False, year_built=None, frontage_m=None,
                   road_width_m=None, farmland=False, premium=False, beachfront=False, subsidised=False) -> dict:
    return {
        "x_road_access": road_access or NOT_STATED,
        "x_condition": condition or NOT_STATED,
        "x_usage": usage or NOT_STATED,
        "x_corner_lot": float(bool(corner_lot)), "x_in_cluster": float(bool(in_cluster)),
        "x_pool": float(bool(pool)), "x_leasehold": float(bool(leasehold)),
        "x_distressed": 0.0,
        "x_farmland": float(bool(farmland)), "x_premium": float(bool(premium)),
        "x_beachfront": float(bool(beachfront)), "x_subsidised": float(bool(subsidised)),
        "x_building_age": _age(year_built, 2026),
        "x_frontage_m": frontage_m if frontage_m else float("nan"),
        "x_road_width_m": road_width_m if road_width_m else float("nan"),
    }
