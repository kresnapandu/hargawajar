"""Copernicus Global Land Service Land Cover 100 m, collection 3 (v3.0.1), epochs 2015-2019.

Source: Zenodo (CC BY 4.0). The originals are GLOBAL single GeoTIFFs (1.7-7 GB each, tiled
256x256, deflate). To stay light on Zenodo and on disk this script reads ONLY the Indonesia
window (lon 94.5..141.5, lat -11.5..6.5, snapped outward to the 256-px block grid) through
HTTP range requests (GDAL /vsicurl) and writes a pixel-identical clipped GeoTIFF
`<original name minus .tif>_IDN.tif`. No resampling: values, grid, dtype, nodata unchanged.

Usage: python hazard_terrain_cgls_lc100.py [layer ...]     (default: the DEFAULT list below)
       python hazard_terrain_cgls_lc100.py --full [layer ...]   -> download whole global files
Resumable: finished outputs are skipped; written to .part then renamed.
"""
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("GDAL_HTTP_USERAGENT", "hargawajar-research/0.1")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "10")
os.environ.setdefault("CPL_VSIL_CURL_CACHE_SIZE", "268435456")

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, clip_remote, fetch  # noqa: E402

RECORDS = {2015: (3939038, "2015-base"), 2016: (3518026, "2016-conso"),
           2017: (3518036, "2017-conso"), 2018: (3518038, "2018-conso"),
           2019: (3939050, "2019-nrt")}
DEFAULT = ["Discrete-Classification-map", "BuiltUp-CoverFraction-layer",
           "Tree-CoverFraction-layer"]
# other layers on Zenodo: Crops-, Grass-, Shrub-, Bare-, PermanentWater-, SeasonalWater-,
# Snow-, MossLichen-CoverFraction-layer, Forest-Type-layer, Change-Confidence-layer,
# Discrete-Classification-proba, DataDensityIndicator
OUT = LAKE / "cgls_lc100"


if __name__ == "__main__":
    args = sys.argv[1:]
    full = "--full" in args
    layers = [a for a in args if not a.startswith("--")] or DEFAULT
    OUT.mkdir(parents=True, exist_ok=True)
    for layer in layers:
        for year, (rec, tag) in RECORDS.items():
            name = f"PROBAV_LC100_global_v3.0.1_{tag}_{layer}_EPSG-4326.tif"
            url = f"https://zenodo.org/api/records/{rec}/files/{name}/content"
            t0 = time.time()
            try:
                if full:
                    st = str(fetch(url, OUT / name, min_interval=1.5, timeout=300,
                                   missing_ok=False))
                else:
                    st = clip_remote(url, OUT / name.replace(".tif", "_IDN.tif"))
            except Exception as e:  # noqa: BLE001
                st = f"error {type(e).__name__}: {str(e)[:300]}"
            print(year, layer, st, f"{time.time()-t0:.0f}s", flush=True)
            if "429" in st or "403" in st:
                sys.exit("Zenodo refused the request; stopping. Re-run later to resume.")
