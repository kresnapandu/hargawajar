"""Listing cleanup: reference area, rent period fixes, outliers, duplicates."""
from __future__ import annotations

import numpy as np
import pandas as pd

# Rough plausibility bounds (rupiah). Anything outside is almost certainly a typo.
PRICE_BOUNDS = {"sale": (30e6, 1e12), "rent": (2e6, 5e10)}          # rent = per year
PPM2_BOUNDS = {"sale": (30e3, 1e9), "rent": (3e3, 5e7)}
AREA_BOUNDS = (10, 1_000_000)


# Each portal spells certificates and furnishing its own way; map them to one set of categories.
# Keys are the portals' own (Indonesian) labels plus the values produced by attributes.py.
_CERT = {"shm": "freehold", "hak milik": "freehold", "freehold": "freehold",
         "hgb": "right_to_build", "hak guna bangunan": "right_to_build", "right to build": "right_to_build",
         "girik": "customary", "strata": "strata", "strata title": "strata"}
_FURN = {"furnished": "furnished", "full furnished": "furnished", "fully furnished": "furnished",
         "semi furnished": "semi_furnished", "unfurnished": "non_furnished", "non furnished": "non_furnished"}


def normalize_labels(df: pd.DataFrame) -> pd.DataFrame:
    """Unknown certificates become 'other'; unknown furnishing (e.g. '0') becomes empty."""
    key = lambda s: s.astype("string").str.strip().str.lower().str.replace(r"[-_\s]+", " ", regex=True)
    cert, furn = key(df["certificate"]), key(df["furnishing"])
    return df.assign(certificate=cert.map(_CERT).where(cert.isna() | cert.isin(_CERT), "other").astype(object),
                     furnishing=furn.map(_FURN).astype(object))


def main_area(df: pd.DataFrame) -> pd.Series:
    """Reference area for price/m2: land for houses and land, building for apartments and shophouses."""
    land, bld = df["land_area"], df["building_area"]
    by_building = df["property_type"].isin(["apartment", "shophouse"])
    return np.where(by_building, bld.fillna(land), land.fillna(bld))


def _fix_rent_period(df: pd.DataFrame) -> pd.DataFrame:
    """Many rental ads give a yearly price but are labelled 'monthly'.

    If the yearly price/m2 (monthly label x12) exceeds 5x the segment median and looks normal
    after dividing by 12, the price is taken to be yearly already.
    """
    rent = df["listing_type"] == "rent"
    monthly = rent & (df["rent_period"] == "monthly")
    yearly = rent & (df["rent_period"].isin(["yearly", "annually"]))
    grp = [df["property_type"], df["province"]]
    ref = df["ppm2"].where(yearly).groupby(grp).transform("median")
    ref = ref.fillna(df["ppm2"].where(rent).div(1).groupby(grp).transform("median") / 3)
    suspect = monthly & (df["ppm2"] > 5 * ref) & (df["ppm2"] / 12 > ref / 4)
    df.loc[suspect, ["price", "ppm2"]] = df.loc[suspect, ["price", "ppm2"]] / 12
    df["rent_period_fixed"] = suspect
    return df


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    stats = {"raw": len(df)}
    df = df.dropna(subset=["price", "lat", "lon"]).copy()
    df["area"] = main_area(df)
    lo, hi = AREA_BOUNDS
    df = df[(df["area"] >= lo) & (df["area"] <= hi)]
    stats["with_price_location_area"] = len(df)
    df["ppm2"] = df["price"] / df["area"]
    df = _fix_rent_period(df)

    keep = pd.Series(True, index=df.index)
    for lt in ("sale", "rent"):
        m = df["listing_type"] == lt
        keep &= ~m | (df["price"].between(*PRICE_BOUNDS[lt]) & df["ppm2"].between(*PPM2_BOUNDS[lt]))
    df = df[keep]
    stats["within_bounds"] = len(df)

    # Outliers relative to the segment (type x province) using a robust z-score (MAD).
    lp = np.log(df["ppm2"])
    g = [df["listing_type"], df["property_type"], df["province"]]
    med = lp.groupby(g).transform("median")
    mad = (lp - med).abs().groupby(g).transform("median").clip(lower=0.15)
    df = df[((lp - med).abs() / (1.4826 * mad)) <= 3.5]
    stats["after_outliers"] = len(df)

    df = df.drop_duplicates(
        subset=["listing_type", "property_type", "district", "price", "land_area", "building_area"]
    )
    stats["deduplicated"] = len(df)
    stats["rents_corrected_to_yearly"] = int(df["rent_period_fixed"].sum())
    return df.reset_index(drop=True), stats
