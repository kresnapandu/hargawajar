"""Sanity check of the hazard_terrain lake: sample every raster product at two known points.

Kelapa Gading, North Jakarta (-6.158, 106.905): flood-prone coastal lowland.
Dago Atas, Bandung        (-6.860, 107.620): high ground (~900-1000 m).
Prints value per product (None = no file covers the point / product not downloaded).
Usage: python hazard_terrain_verify.py [lat lon name]...
"""
import glob
import sys
from pathlib import Path

import rasterio

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE  # noqa: E402

POINTS = [("Kelapa Gading", -6.158, 106.905), ("Dago Atas", -6.860, 107.620)]

WC = {10: "Tree cover", 20: "Shrubland", 30: "Grassland", 40: "Cropland", 50: "Built-up",
      60: "Bare/sparse", 70: "Snow/ice", 80: "Permanent water", 90: "Herbaceous wetland",
      95: "Mangroves", 100: "Moss/lichen"}
CGLS = {0: "unknown", 20: "Shrubs", 30: "Herbaceous veg", 40: "Cropland", 50: "Urban/built-up",
        60: "Bare/sparse", 70: "Snow/ice", 80: "Permanent water", 90: "Herbaceous wetland",
        100: "Moss/lichen", 111: "Closed forest evergreen needle",
        112: "Closed forest evergreen broadleaf", 113: "Closed forest deciduous needle",
        114: "Closed forest deciduous broadleaf", 115: "Closed forest mixed",
        116: "Closed forest unknown", 121: "Open forest evergreen needle",
        122: "Open forest evergreen broadleaf", 123: "Open forest deciduous needle",
        124: "Open forest deciduous broadleaf", 125: "Open forest mixed",
        126: "Open forest unknown", 200: "Open sea"}

PRODUCTS = [  # (label, glob relative to LAKE, value decoder)
    ("CopDEM GLO-30 elevation [m EGM2008]", "copdem_glo30/*.tif", None),
    ("CopDEM GLO-90 elevation [m EGM2008]", "copdem_glo90/*.tif", None),
    ("JRC GloFAS river flood depth RP10 [m]", "jrc_glofas_flood/RP10/*_depth.tif", None),
    ("JRC GloFAS river flood depth RP100 [m]", "jrc_glofas_flood/RP100/*_depth.tif", None),
    ("JRC GloFAS river flood depth RP500 [m]", "jrc_glofas_flood/RP500/*_depth.tif", None),
    ("JRC GloFAS permanent water", "jrc_glofas_flood/Permanent_WaterBodies/*.tif", None),
    ("Aqueduct riverine depth hist RP10 [m]",
     "aqueduct_floods/inunriver_historical_*_rp00010.tif", None),
    ("Aqueduct riverine depth hist RP100 [m]",
     "aqueduct_floods/inunriver_historical_*_rp00100.tif", None),
    ("Aqueduct riverine depth RCP8.5 2050 RP100 HadGEM2 [m]",
     "aqueduct_floods/inunriver_rcp8p5_0000HadGEM2-ES_2050_rp00100.tif", None),
    ("Aqueduct coastal depth hist+subsidence RP10 [m]",
     "aqueduct_floods/inuncoast_historical_wtsub_hist_rp0010_0.tif", None),
    ("Aqueduct coastal depth hist+subsidence RP100 [m]",
     "aqueduct_floods/inuncoast_historical_wtsub_hist_rp0100_0.tif", None),
    ("Aqueduct coastal depth RCP8.5 2050 +subsidence RP100 [m]",
     "aqueduct_floods/inuncoast_rcp8p5_wtsub_2050_rp0100_0.tif", None),
    ("Aqueduct coastal depth RCP8.5 2080 +subsidence RP100 [m]",
     "aqueduct_floods/inuncoast_rcp8p5_wtsub_2080_rp0100_0.tif", None),
    ("Deltares coastal depth 2018 RP100 [m]",
     "deltares_coastal_floods/*2018slr_rp0100_masked.nc", None),
    ("Deltares coastal depth 2050 RP100 [m]",
     "deltares_coastal_floods/*2050slr_rp0100_masked.nc", None),
    ("ESA WorldCover 2020 class", "worldcover_2020/*.tif", WC),
    ("ESA WorldCover 2021 class", "worldcover_2021/*.tif", WC),
    ("CGLS LC100 2015 class", "cgls_lc100/*2015-base_Discrete-Classification-map*.tif", CGLS),
    ("CGLS LC100 2019 class", "cgls_lc100/*2019-nrt_Discrete-Classification-map*.tif", CGLS),
    ("CGLS LC100 2015 built-up fraction [%]", "cgls_lc100/*2015-base_BuiltUp*.tif", None),
    ("CGLS LC100 2019 built-up fraction [%]", "cgls_lc100/*2019-nrt_BuiltUp*.tif", None),
    ("CGLS LC100 2019 tree fraction [%]", "cgls_lc100/*2019-nrt_Tree*.tif", None),
    ("GSW water occurrence [%]", "jrc_gsw/occurrence/*.tif", None),
    ("GSW seasonality [months]", "jrc_gsw/seasonality/*.tif", None),
    ("GSW max extent [0/1]", "jrc_gsw/extent/*.tif", None),
    ("NASA landslide susceptibility [1-5]", "nasa_landslide_susceptibility/*.tif", None),
    ("GEM PGA 475y rock [g]", "gem_seismic_hazard/**/*.tif", None),
    ("Subsidence Davydzenka2024 (see SOURCE.md for unit)",
     "subsidence_davydzenka2024/ds03_IDN.tif", None),
]


def sample(pattern: str, lat: float, lon: float):
    for p in sorted(glob.glob(str(LAKE / pattern), recursive=True)):
        path = f'NETCDF:"{p}":inun' if p.endswith(".nc") else p
        try:
            with rasterio.open(path) as ds:
                b = ds.bounds
                if not (b.left <= lon < b.right and b.bottom <= lat < b.top):
                    continue
                v = next(ds.sample([(lon, lat)]))[0]
                nod = ds.nodata
                return (None if (nod is not None and v == nod) else v.item(),
                        Path(p).name, nod)
        except Exception as e:  # noqa: BLE001
            return (f"ERR {type(e).__name__}: {str(e)[:80]}", Path(p).name, None)
    return (None, "-", None)


if __name__ == "__main__":
    a = sys.argv[1:]
    pts = [(a[i + 2], float(a[i]), float(a[i + 1])) for i in range(0, len(a), 3)] or POINTS
    print(f"{'product':58s} " + " | ".join(f"{n:>22s}" for n, _, _ in pts))
    for label, pat, dec in PRODUCTS:
        cells = []
        for _, lat, lon in pts:
            v, f, nod = sample(pat, lat, lon)
            if f == "-":
                cells.append("(no file)")
            elif v is None:
                cells.append(f"nodata({nod})")
            elif dec and v in dec:
                cells.append(f"{v} {dec[v]}")
            elif isinstance(v, float):
                cells.append(f"{v:.3f}")
            else:
                cells.append(str(v))
        print(f"{label:58s} " + " | ".join(f"{c:>22s}" for c in cells))
