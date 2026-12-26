"""Building growth 2016-2023 from Google Open Buildings 2.5D Temporal (~64 m aggregates).

Source: data/lake/google_buildings/temporal/agg64m (see SOURCE.md there). Each GeoTIFF has 24
bands: presence, count and height for 2016..2023. Presence is model confidence (not binary), so
the absolute level is only an index; the trend is what carries meaning.
"""
from __future__ import annotations

import csv
from functools import lru_cache

import numpy as np

from ..config import DATA

AGG = DATA / "lake" / "google_buildings" / "temporal" / "agg64m"
YEARS = np.arange(2016, 2024)
TILE_M = 12500.0
FEATURE_NAMES = [
    "built_frac_1km", "built_growth_1km", "built_slope_1km", "built_accel_1km",
    "bldg_count_1km", "count_growth_1km", "volume_growth_1km", "height_idx_1km",
    "built_frac_3km", "built_growth_3km",
]
_NAN = dict.fromkeys(FEATURE_NAMES, float("nan"))


@lru_cache(maxsize=1)
def _tiles() -> dict[int, tuple[np.ndarray, np.ndarray, list[str]]]:
    """epsg -> (x0, y0, relative path) for tiles that were processed successfully."""
    by: dict[int, dict[str, tuple[float, float, str]]] = {}
    done = AGG / "_done.csv"
    if not done.exists():
        return {}
    with open(done, newline="") as fh:
        for r in csv.reader(fh):
            if len(r) >= 7 and r[1] == "ok":
                by.setdefault(int(r[3]), {})[r[0]] = (float(r[4]), float(r[5]), r[6])
    return {e: (np.array([v[0] for v in d.values()]), np.array([v[1] for v in d.values()]),
                [v[2] for v in d.values()]) for e, d in by.items()}


@lru_cache(maxsize=512)
def _read(rel: str):
    import rasterio

    with rasterio.open(AGG / rel) as r:
        return r.read(), r.transform


@lru_cache(maxsize=16)
def _transformer(epsg: int):
    from pyproj import Transformer

    return Transformer.from_crs(4326, epsg, always_xy=True)


def series(lat: float, lon: float, radius_m: float) -> dict[str, np.ndarray] | None:
    """Yearly series within a radius: built_m2, built_frac, count, volume_m3. None without data."""
    acc = np.zeros((3, len(YEARS)))
    n = np.zeros(len(YEARS))
    cell = float("nan")
    for epsg, (x0s, y0s, rels) in _tiles().items():
        if abs(((epsg % 100) * 6 - 183) - lon) > 9:  # UTM zone far from the point
            continue
        x, y = _transformer(epsg).transform(lon, lat)
        hit = np.nonzero((x + radius_m >= x0s) & (x - radius_m <= x0s + TILE_M)
                         & (y - radius_m <= y0s) & (y + radius_m >= y0s - TILE_M))[0]
        for i in hit:
            a, tr = _read(rels[i])
            ny, nx = a.shape[1:]
            cx = x0s[i] + (np.arange(nx) + 0.5) * tr.a
            cy = y0s[i] + (np.arange(ny) + 0.5) * tr.e
            m = ((cx[None, :] - x) ** 2 + (cy[:, None] - y) ** 2 <= radius_m ** 2) & ~np.isnan(a).all(axis=0)
            if not m.any():
                continue
            v = a[:, m].reshape(3, len(YEARS), -1)  # source grids can differ by year: sum per year
            acc += np.nansum(v, axis=2)
            n += (~np.isnan(v[0])).sum(axis=1)
            cell = tr.a * -tr.e
    if not (n > 0).all():
        return None
    # Neighbouring tiles can both be valid over the same area, so raw sums may double count.
    # Every quantity is normalised per cell, then multiplied by the circle's ideal cell count.
    ideal = np.pi * radius_m ** 2 / cell
    return {"built_m2": acc[0] / n * ideal * cell, "built_frac": acc[0] / n,
            "count": acc[1] / n * ideal, "volume_m3": acc[2] / n * ideal * cell}


def _growth(s: np.ndarray, a: int = 0, b: int = 7) -> float:
    """Log growth per year; averaging two years at each end dampens model noise."""
    v0, v1 = s[a:a + 2].mean(), s[b - 1:b + 1].mean()
    if v0 <= 0 or v1 <= 0:
        return float("nan")
    return float(np.log(v1 / v0) / (b - a - 1))


def growth_features(lat: float, lon: float) -> dict[str, float]:
    if not _tiles():
        return dict(_NAN)
    f = dict(_NAN)
    s1 = series(lat, lon, 1000.0)
    if s1 is not None:
        t = YEARS - 2016
        f["built_frac_1km"] = float(s1["built_frac"][-2:].mean())
        f["built_growth_1km"] = _growth(s1["built_m2"])
        f["built_slope_1km"] = float(np.polyfit(t, s1["built_frac"], 1)[0])  # safe for empty land
        early = np.log(max(s1["built_m2"][3], 1.0) / max(s1["built_m2"][0], 1.0)) / 3   # 2016->2019
        late = np.log(max(s1["built_m2"][7], 1.0) / max(s1["built_m2"][4], 1.0)) / 3    # 2020->2023
        f["built_accel_1km"] = float(late - early)
        f["bldg_count_1km"] = float(s1["count"][-2:].mean())
        f["count_growth_1km"] = _growth(s1["count"])
        f["volume_growth_1km"] = _growth(s1["volume_m3"])
        built = s1["built_m2"][-2:].mean()
        f["height_idx_1km"] = float(s1["volume_m3"][-2:].mean() / built) if built > 0 else float("nan")
    s3 = series(lat, lon, 3000.0)
    if s3 is not None:
        f["built_frac_3km"] = float(s3["built_frac"][-2:].mean())
        f["built_growth_3km"] = _growth(s3["built_m2"])
    return f
