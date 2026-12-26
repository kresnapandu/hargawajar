"""Population density from the WorldPop 1 km raster (people per ~1 km^2 cell)."""
from __future__ import annotations

from functools import lru_cache

import httpx
import numpy as np

from ..config import USER_AGENT, WORLDPOP_TIF

URL = ("https://data.worldpop.org/GIS/Population/Global_2000_2020_1km_UNadj/2020/IDN/"
       "idn_ppp_2020_1km_Aggregated_UNadj.tif")


def download() -> str:
    if WORLDPOP_TIF.exists():
        return f"already present: {WORLDPOP_TIF}"
    tmp = WORLDPOP_TIF.with_suffix(".part")
    with httpx.stream("GET", URL, headers={"User-Agent": USER_AGENT}, timeout=120,
                      follow_redirects=True) as r:
        r.raise_for_status()
        with open(tmp, "wb") as fh:
            for chunk in r.iter_bytes(1 << 20):
                fh.write(chunk)
    tmp.replace(WORLDPOP_TIF)
    return f"saved: {WORLDPOP_TIF} ({WORLDPOP_TIF.stat().st_size / 1e6:.1f} MB)"


@lru_cache(maxsize=1)
def _dataset():
    if not WORLDPOP_TIF.exists():
        return None
    import rasterio

    return rasterio.open(WORLDPOP_TIF)


def density(lat: float, lon: float) -> tuple[float, float]:
    """(density in the point's cell, mean of the surrounding 5x5 cells); NaN if the raster is missing."""
    ds = _dataset()
    if ds is None or lat is None or lon is None:
        return float("nan"), float("nan")
    from rasterio.windows import Window

    row, col = ds.index(lon, lat)
    if not (0 <= row < ds.height and 0 <= col < ds.width):
        return float("nan"), float("nan")
    r0, c0 = max(row - 2, 0), max(col - 2, 0)
    win = ds.read(1, window=Window(c0, r0, min(5, ds.width - c0), min(5, ds.height - r0))).astype(float)
    if ds.nodata is not None:
        win[win == ds.nodata] = np.nan
    win[win < 0] = np.nan
    center = win[min(row - r0, win.shape[0] - 1), min(col - c0, win.shape[1] - 1)]
    area_mean = float(np.nanmean(win)) if np.isfinite(win).any() else float("nan")
    return (float(center) if np.isfinite(center) else area_mean), area_mean
