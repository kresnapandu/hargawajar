"""Socioeconomic proxies: Meta's Relative Wealth Index (2.4 km grid) and night lights (Li et al., ~1 km).

Licence note: RWI is CC BY-NC 4.0 (non-commercial). Disable it with HARGAWAJAR_NO_NC=1 if the
model is used in a commercial product.
"""
from __future__ import annotations

import os
from functools import lru_cache

import numpy as np

from ..config import DATA

ROOT = DATA / "lake" / "socioeconomic"
RWI_CSV = ROOT / "meta_rwi"
NTL_DIR = ROOT / "ntl_harmonized_li_1992_2024"
FEATURE_NAMES = ["rwi", "ntl_2024", "ntl_growth_2014_2024"]
USE_NC = os.environ.get("HARGAWAJAR_NO_NC") != "1"


@lru_cache(maxsize=1)
def _rwi():
    files = sorted(RWI_CSV.glob("*.csv")) if RWI_CSV.exists() else []
    if not files or not USE_NC:
        return None
    import pandas as pd
    from scipy.spatial import cKDTree

    d = pd.read_csv(files[0])
    return cKDTree(d[["latitude", "longitude"]].to_numpy()), d["rwi"].to_numpy()


@lru_cache(maxsize=4)
def _ntl(year: int):
    hits = sorted(NTL_DIR.glob(f"Harmonized_DN_NTL_{year}_*_IDN.tif")) if NTL_DIR.exists() else []
    if not hits:
        return None
    import rasterio

    return rasterio.open(hits[-1])


def _ntl_at(year: int, lat: float, lon: float) -> float:
    ds = _ntl(year)
    if ds is None:
        return float("nan")
    from rasterio.windows import Window

    row, col = ds.index(lon, lat)
    if not (1 <= row < ds.height - 1 and 1 <= col < ds.width - 1):
        return float("nan")
    return float(ds.read(1, window=Window(col - 1, row - 1, 3, 3)).astype(float).mean())  # 3x3 km mean


def socio_features(lat: float, lon: float) -> dict[str, float]:
    f = dict.fromkeys(FEATURE_NAMES, float("nan"))
    rwi = _rwi()
    if rwi is not None:
        dist, i = rwi[0].query([lat, lon])
        if dist <= 0.03:  # ~3 km; RWI cells exist only in populated areas
            f["rwi"] = float(rwi[1][i])
    a, b = _ntl_at(2014, lat, lon), _ntl_at(2024, lat, lon)
    f["ntl_2024"] = b
    if np.isfinite(a) and np.isfinite(b):
        f["ntl_growth_2014_2024"] = float(np.log((b + 1) / (a + 1)) / 10)
    return f
