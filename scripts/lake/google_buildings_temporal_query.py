"""Query the ~64 m Open Buildings Temporal aggregates (agg64m) at a point + radius.

  from google_buildings_temporal_query import series_at
  df = series_at(-6.30, 106.65, 1000)     # one row per year 2016..2023

Columns: built_m2 (sum presence * cell area: confidence-weighted built-up area), built_frac,
count (fractional building count), volume_m3 (sum mean-height * cell area), bldg_height_m
(volume / built_m2 = presence-weighted mean building height), n_cells.
Overlapping tiles are de-duplicated on a local grid (see series_at).
CLI: python google_buildings_temporal_query.py <lat> <lon> [radius_m]"""
from pathlib import Path
import os, sys, csv, functools
import numpy as np
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/google_buildings/temporal/agg64m")
YEARS = list(range(2016, 2024)); SIZE = 12500.0

@functools.lru_cache(1)
def _tiles():
    t = {}
    with open(os.path.join(OUT, "_done.csv"), newline="") as f:
        for r in csv.reader(f):
            if len(r) >= 7 and r[1] == "ok": t[r[0]] = (int(r[3]), float(r[4]), float(r[5]), r[6])
    return list(t.values())

@functools.lru_cache(64)
def _read(rel):
    import rasterio
    with rasterio.open(os.path.join(OUT, rel)) as r: return r.read(), r.transform

@functools.lru_cache(32)
def _tf(epsg):
    from pyproj import Transformer
    return Transformer.from_crs(4326, epsg, always_xy=True)

def series_at(lat, lon, radius_m=1000.0):
    import pandas as pd
    # Neighbouring source tiles (adjacent S2 cells, or the other UTM zone) can BOTH hold valid data in an
    # overlap margin, and in some cells the tile grid origin differs between years. So every cell is
    # binned on a local 63.776 m grid centred on the query point and, per year, values from different
    # files falling in the same bin are averaged (not summed) before summing over bins.
    cell = SIZE / 196.0; nb = int(radius_m // cell) + 3; side = 2 * nb + 1
    tot = np.zeros((3, len(YEARS), side * side)); cnt = np.zeros((len(YEARS), side * side))
    for epsg in {t[0] for t in _tiles()}:
        if abs(((epsg % 100) * 6 - 183) - lon) > 9: continue
        x, y = _tf(epsg).transform(lon, lat)
        for e, x0, y0, rel in _tiles():
            if e != epsg or x + radius_m < x0 or x - radius_m > x0 + SIZE or y - radius_m > y0 or y + radius_m < y0 - SIZE: continue
            a, tr = _read(rel); ny, nx = a.shape[1:]
            cx = x0 + (np.arange(nx) + 0.5) * tr.a - x; cy = y0 + (np.arange(ny) + 0.5) * tr.e - y
            m = cx[None, :] ** 2 + cy[:, None] ** 2 <= radius_m ** 2
            if not m.any(): continue
            iy, ix = np.nonzero(m)
            b = (np.floor(cy[iy] / cell).astype(int) + nb) * side + np.floor(cx[ix] / cell).astype(int) + nb
            v = a[:, m].reshape(3, len(YEARS), -1); ok = ~np.isnan(v[0])
            for k in range(len(YEARS)):
                o = ok[k]
                np.add.at(cnt[k], b[o], 1)
                for j in range(3): np.add.at(tot[j, k], b[o], np.nan_to_num(v[j, k, o]))
    with np.errstate(invalid="ignore", divide="ignore"):
        per_bin = np.where(cnt > 0, tot / cnt, 0.0)          # (3, years, bins) mean across overlapping files
    acc = per_bin.sum(axis=2); n = (cnt > 0).sum(axis=1)
    cell_area = cell * cell
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = np.where(n > 0, acc[0] / n, np.nan)
    df = pd.DataFrame({"year": YEARS, "built_m2": acc[0] * cell_area, "built_frac": frac,
                       "count": acc[1], "volume_m3": acc[2] * cell_area})
    df["bldg_height_m"] = df.volume_m3 / df.built_m2
    df["n_cells"] = n.astype(int)
    df.loc[df.n_cells == 0, ["built_m2", "count", "volume_m3"]] = np.nan
    return df

def growth(df, a=2016, b=2023, col="built_m2", smooth=True):
    """Annualised log growth. smooth=True uses mean(first two years) vs mean(last two years) to damp
    year-to-year model noise (2016-2017 used fewer Sentinel-2 frames)."""
    s = df.set_index("year")[col]
    if smooth: v0, v1, span = s[[a, a + 1]].mean(), s[[b - 1, b]].mean(), (b - a - 1)
    else: v0, v1, span = s[a], s[b], (b - a)
    return float(np.log((v1 + 1e-9) / (v0 + 1e-9)) / span)

if __name__ == "__main__":
    import pandas as pd
    lat, lon = float(sys.argv[1]), float(sys.argv[2]); rad = float(sys.argv[3]) if len(sys.argv) > 3 else 1000.0
    df = series_at(lat, lon, rad)
    pd.set_option("display.width", 200); print(df.round(3).to_string(index=False))
    for c in ("built_m2", "count", "volume_m3", "bldg_height_m"):
        print(f"{c}: annualised log growth 2016->2023 raw {growth(df, col=c, smooth=False):+.4f}  smoothed {growth(df, col=c):+.4f}")
    k = np.polyfit(np.array(YEARS) - 2016, df.built_frac, 1)[0]
    print(f"built_frac OLS slope: {k:+.5f} per year")
