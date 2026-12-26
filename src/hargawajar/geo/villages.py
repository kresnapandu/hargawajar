"""Places listings in their village (the lowest administrative level) instead of the district centre by matching names.

Source: data/lake/admin_public/village_points.parquet (83,611 villages, 2025 Ministry of Home
Affairs codes). Uses the `inside_*` points, which are guaranteed to lie inside the polygon.
"""
from __future__ import annotations

import re
from functools import lru_cache

import numpy as np
import pandas as pd

from ..config import DATA
from .osm import haversine_km

TABLE = DATA / "lake" / "admin_public" / "village_points.parquet"
MAX_SHIFT_KM = 20.0  # a match farther than this from the original district point is treated as a wrong name

_PAREN = re.compile(r"\(.*?\)")
_PREFIX = re.compile(r"^(kota administrasi|kabupaten administrasi|kota adm\.?|kabupaten adm\.?|"
                     r"kabupaten|kab\.?|kota|kecamatan|kec\.?|kelurahan|kel\.?|desa)\s+")
_NONALNUM = re.compile(r"[^a-z0-9]")


def norm(name) -> str:
    if not isinstance(name, str):
        return ""
    s = _PAREN.sub(" ", name.lower()).strip()
    s = _PREFIX.sub("", s)
    return _NONALNUM.sub("", s)


@lru_cache(maxsize=1)
def _index():
    if not TABLE.exists():
        return None
    t = pd.read_parquet(TABLE, columns=["city", "district", "village", "inside_lat", "inside_lon"])
    city, district, village = (t[c].map(norm) for c in ("city", "district", "village"))
    lat, lon = t["inside_lat"].to_numpy(), t["inside_lon"].to_numpy()
    full: dict[tuple, int] = {}
    by_city_village: dict[tuple, list[int]] = {}
    for i, key in enumerate(zip(city, district, village)):
        full.setdefault(key, i)
        by_city_village.setdefault((key[0], key[2]), []).append(i)
    return full, by_city_village, lat, lon


def locate(city, district, subdistrict, lat0=None, lon0=None) -> tuple[float, float] | None:
    """(lat, lon) of the village, or None if the name does not match or the result is implausible."""
    ix = _index()
    if ix is None or not isinstance(subdistrict, str):
        return None
    full, by_city_village, lat, lon = ix
    c, k = norm(city), norm(district)
    # Portals sometimes give an alternative spelling in brackets: "Sarua (Serua)". Try both.
    names = [norm(subdistrict)] + [norm(m.strip("()")) for m in _PAREN.findall(subdistrict)]
    i = None
    for d in filter(None, names):
        i = full.get((c, k, d))
        if i is None:
            cands = by_city_village.get((c, d), [])
            if len(cands) == 1:  # duplicate village names within a city: do not guess
                i = cands[0]
        if i is not None:
            break
    if i is None:
        return None
    if lat0 is not None and not pd.isna(lat0):
        if haversine_km(lat0, lon0, np.array([lat[i]]), np.array([lon[i]]))[0] > MAX_SHIFT_KM:
            return None
    return float(lat[i]), float(lon[i])


def refine(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Move district-level listing coordinates to their village when the name matches."""
    df = df.copy()
    n = 0
    for idx, r in df[df["geo_precision"].isin(["district"]) & df["subdistrict"].notna()].iterrows():
        hit = locate(r["city"], r["district"], r["subdistrict"], r["lat"], r["lon"])
        if hit:
            df.at[idx, "lat"], df.at[idx, "lon"] = hit
            df.at[idx, "geo_precision"] = "subdistrict"
            n += 1
    return df, n
