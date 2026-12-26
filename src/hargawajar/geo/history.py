"""Long-term history of a location: settlement age (WSF-Evolution 1985-2015, DLR) and
population growth (yearly WorldPop 1 km, 2000-2020).

Sources are in data/lake/settlement_history (see SOURCE.md there). For each ~30 m pixel,
WSF-Evolution stores the first year it was detected as settled (0 = not built up by 2015).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from ..config import DATA

ROOT = DATA / "lake" / "settlement_history"
WSF = ROOT / "wsf_evolution" / "tiles"
POP = ROOT / "worldpop" / "ppp_1km_UNadj_2000_2020"
RADIUS_M = 1000.0
FEATURE_NAMES = [
    "settled_share_1985", "settled_share_2000", "settled_share_2015", "settled_after_2000",
    "settled_median_year", "pop_cagr_2000_2020", "pop_cagr_2010_2020",
]


@lru_cache(maxsize=32)
def _wsf(lon0: int, lat0: int):
    path = WSF / f"WSFevolution_v1_{lon0}_{lat0}.tif"
    if not path.exists():
        return None
    import rasterio

    return rasterio.open(path)


@lru_cache(maxsize=32)
def _pop(year: int):
    path = POP / f"idn_ppp_{year}_1km_Aggregated_UNadj.tif"
    if not path.exists():
        return None
    import rasterio

    return rasterio.open(path)


def _settlement(lat: float, lon: float) -> dict[str, float]:
    out = dict.fromkeys(FEATURE_NAMES[:5], float("nan"))
    ds = _wsf(int(math.floor(lon / 2) * 2), int(math.floor(lat / 2) * 2))
    if ds is None:
        return out
    from rasterio.windows import Window

    row, col = ds.index(lon, lat)
    ry = int(math.ceil(RADIUS_M / (abs(ds.res[1]) * 111320)))
    rx = int(math.ceil(RADIUS_M / (ds.res[0] * 111320 * math.cos(math.radians(lat)))))
    r0, c0 = max(row - ry, 0), max(col - rx, 0)
    r1, c1 = min(row + ry + 1, ds.height), min(col + rx + 1, ds.width)
    if r1 <= r0 or c1 <= c0:
        return out
    a = ds.read(1, window=Window(c0, r0, c1 - c0, r1 - r0))
    yy = (np.arange(r0, r1) - row)[:, None] * abs(ds.res[1]) * 111320
    xx = (np.arange(c0, c1) - col)[None, :] * ds.res[0] * 111320 * math.cos(math.radians(lat))
    v = a[(yy ** 2 + xx ** 2) <= RADIUS_M ** 2]  # window is clipped at tile edges: approximation
    if v.size == 0:
        return out
    settled = v > 0
    for year in (1985, 2000, 2015):
        out[f"settled_share_{year}"] = float((settled & (v <= year)).mean())
    out["settled_after_2000"] = out["settled_share_2015"] - out["settled_share_2000"]
    if settled.any():
        out["settled_median_year"] = float(np.median(v[settled]))
    return out


def _pop_at(year: int, lat: float, lon: float) -> float:
    ds = _pop(year)
    if ds is None:
        return float("nan")
    from rasterio.windows import Window

    row, col = ds.index(lon, lat)
    if not (1 <= row < ds.height - 1 and 1 <= col < ds.width - 1):
        return float("nan")
    w = ds.read(1, window=Window(col - 1, row - 1, 3, 3)).astype(float)  # 3x3 km dampens cell noise
    w[w < 0] = np.nan
    return float(np.nansum(w)) if np.isfinite(w).any() else float("nan")


def history_features(lat: float, lon: float) -> dict[str, float]:
    f = _settlement(lat, lon)
    p00, p10, p20 = (_pop_at(y, lat, lon) for y in (2000, 2010, 2020))
    floor = 50.0  # people per 9 km2; stops CAGR exploding from a near-zero base
    f["pop_cagr_2000_2020"] = (float((max(p20, floor) / max(p00, floor)) ** (1 / 20) - 1)
                               if np.isfinite(p00) and np.isfinite(p20) else float("nan"))
    f["pop_cagr_2010_2020"] = (float((max(p20, floor) / max(p10, floor)) ** (1 / 10) - 1)
                               if np.isfinite(p10) and np.isfinite(p20) else float("nan"))
    return f
