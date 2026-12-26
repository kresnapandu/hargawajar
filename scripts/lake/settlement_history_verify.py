"""Sanity check + reference recipe for the settlement_history lake.

Prints, for a fast-growing point (BSD City / Serpong) and a stable old-city point (Menteng):
  * GHSL built-up surface (and volume / NRES / population where downloaded) per epoch:
    cell value, and sums within 500 m and 2 km, plus CAGR over the last 5/10/20 years
  * WorldPop population per year (1 km cell)
  * WSF-Evolution built share by year within 500 m / 2 km
Run: python scripts\\lake\\settlement_history_verify.py
"""
from pathlib import Path
import glob
import math
import os
import re

import numpy as np
import rasterio
from rasterio.windows import Window

LAKE = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history")
POINTS = [("Serpong/BSD", -6.30, 106.65), ("Menteng", -6.195, 106.83)]
EPOCHS = [1975, 1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025, 2030]


def disc_sum(src, lat, lon, radius_m, nodata=None, binary_le=None):
    """Sum of raster values (or count share if binary_le) in a true-metre disc around lat/lon.
    Works for any EPSG:4326 raster; accounts for cos(lat) shrink of pixel width."""
    rx, ry = src.res
    my = ry * 111320.0
    mx = rx * 111320.0 * math.cos(math.radians(lat))
    ky, kx = int(math.ceil(radius_m / my)), int(math.ceil(radius_m / mx))
    r, c = src.index(lon, lat)
    a = src.read(1, window=Window(c - kx, r - ky, 2 * kx + 1, 2 * ky + 1), boundless=True,
                 fill_value=0).astype("float64")
    yy, xx = np.ogrid[-ky:ky + 1, -kx:kx + 1]
    m = (yy * my) ** 2 + (xx * mx) ** 2 <= radius_m ** 2
    if binary_le is not None:
        return float(((a > 0) & (a <= binary_le) & m).sum() / m.sum())
    if nodata is not None:
        a[a == nodata] = 0
    a[~np.isfinite(a)] = 0
    a[a < 0] = 0
    return float(a[m].sum())


def cagr(v_now, v_then, years, floor=1.0):
    """Compound annual growth rate with a small floor so empty->built does not divide by zero."""
    return (max(v_now, floor) / max(v_then, floor)) ** (1.0 / years) - 1.0


def ghsl_layer(name, epoch, grid="4326_3ss"):
    """Path of the tile set (VRT if built, else the tile containing Jakarta) for a layer/epoch."""
    d = f"GHS_{name}_E{epoch}_GLOBE_R2023A_{grid}"
    vrt = os.path.join(LAKE, "ghsl", d + ".vrt")
    if os.path.exists(vrt):
        return vrt
    t = glob.glob(os.path.join(LAKE, "ghsl", d, "*_R10_C29.tif"))
    return t[0] if t else None


def main():
    for name, lat, lon in POINTS:
        print(f"\n=== {name} (lat {lat}, lon {lon}) ===")
        for lay, unit, nod in [("BUILT_S", "m2 built", 65535), ("BUILT_S_NRES", "m2 non-res built", 65535),
                               ("BUILT_V", "m3 built", 4294967295), ("POP", "people", -200)]:
            rows = {}
            for e in EPOCHS:
                p = ghsl_layer(lay, e)
                if not p:
                    continue
                with rasterio.open(p) as s:
                    cell = float(list(s.sample([(lon, lat)]))[0][0])
                    rows[e] = (cell, disc_sum(s, lat, lon, 500, nod), disc_sum(s, lat, lon, 2000, nod))
            if not rows:
                print(f"GHSL {lay}: not downloaded yet")
                continue
            print(f"GHSL {lay} [{unit}]  epoch: cell | sum<=500m | sum<=2km")
            for e, (c, a, b) in rows.items():
                print(f"  {e}: {c:10.1f} | {a:12.0f} | {b:13.0f}")
            for rad_i, rad in ((1, "500m"), (2, "2km")):
                out = []
                for n in (5, 10, 20):
                    if 2020 in rows and 2020 - n in rows:
                        out.append(f"{n}y(={2020 - n}->2020) {100 * cagr(rows[2020][rad_i], rows[2020 - n][rad_i], n):6.2f}%/y")
                if out:
                    print(f"  CAGR {rad}: " + "  ".join(out))
        # GHSL single-epoch height
        for lay in ("BUILT_H_ANBH", "BUILT_H_AGBH"):
            p = ghsl_layer(lay, 2018)
            if p:
                with rasterio.open(p) as s:
                    print(f"GHSL {lay} 2018 [m]: {float(list(s.sample([(lon, lat)]))[0][0]):.2f}")
        p = None
        sm = {}
        for e in EPOCHS:
            p = ghsl_layer("SMOD", e, "4326_30ss")
            if p:
                with rasterio.open(p) as s:
                    sm[e] = int(list(s.sample([(lon, lat)]))[0][0])
        if sm:
            print("GHSL SMOD class per epoch:", sm)
        # WorldPop yearly
        wp = {}
        pats = [("ppp_1km_UNadj_2000_2020", r"idn_ppp_(\d{4})_1km_Aggregated_UNadj\.tif"),
                ("ppp_1km_UNadj_2021_2022", r"idn_ppp_(\d{4})_1km_UNadj\.tif")]
        for sub, pat in pats:
            for f in sorted(glob.glob(os.path.join(LAKE, "worldpop", sub, "*.tif"))):
                mm = re.fullmatch(pat, os.path.basename(f))
                if mm:
                    with rasterio.open(f) as s:
                        wp[int(mm.group(1))] = float(list(s.sample([(lon, lat)]))[0][0])
        if wp:
            print("WorldPop 1km UNadj unconstrained [people per ~1km cell] per year:")
            print("  " + "  ".join(f"{y}:{v:.0f}" for y, v in sorted(wp.items())))
            ys = sorted(wp)
            if 2000 in wp and 2020 in wp:
                print(f"  CAGR 2000->2020 {100 * cagr(wp[2020], wp[2000], 20):.2f}%/y ; 2010->2020 {100 * cagr(wp[2020], wp[2010], 10):.2f}%/y")
        r25 = {}
        for f in sorted(glob.glob(os.path.join(LAKE, "worldpop", "R2025A_1km_ua_constrained", "*.tif"))):
            y = int(re.search(r"idn_pop_(\d{4})_", f).group(1))
            with rasterio.open(f) as s:
                r25[y] = float(list(s.sample([(lon, lat)]))[0][0])
        if r25:
            print("WorldPop R2025A 1km UA constrained per year:")
            print("  " + "  ".join(f"{y}:{v:.0f}" for y, v in sorted(r25.items())))
        # WSF evolution
        tl = f"WSFevolution_v1_{int(math.floor(lon / 2) * 2)}_{int(math.floor(lat / 2) * 2)}.tif"
        f = os.path.join(LAKE, "wsf_evolution", "tiles", tl)
        if os.path.exists(f):
            with rasterio.open(f) as s:
                for rad in (500, 2000):
                    sh = {y: disc_sum(s, lat, lon, rad, binary_le=y) for y in (1985, 1990, 1995, 2000, 2005, 2010, 2015)}
                    print(f"WSF-Evolution settlement share <= {rad} m: " + "  ".join(f"{y}:{v:.3f}" for y, v in sh.items()))


if __name__ == "__main__":
    main()
