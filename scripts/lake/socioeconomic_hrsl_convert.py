"""Convert the Meta HRSL population GeoTIFFs (87.7 GB uncompressed inside ~187 MB zips) into
deflate-compressed, tiled GeoTIFFs that can be window-read directly:
  meta_hrsl_population/cog/<name>_deflate.tif
Reads sequentially through GDAL /vsizip/ (no 87 GB extraction). Resumable (skips finished outputs).
Usage: python socioeconomic_hrsl_convert.py [general men women ...]   (default: general)
"""
import glob
import os
import sys

import rasterio
from rasterio.windows import Window

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import LAKE  # noqa: E402

D = os.path.join(LAKE, "meta_hrsl_population")


def convert(zpath):
    name = os.path.basename(zpath).replace("_geotiff.zip", "")
    dst = os.path.join(D, "cog", name + "_deflate.tif")
    if os.path.exists(dst):
        print("skip", dst)
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    src_path = "/vsizip/" + zpath.replace(os.sep, "/") + "/" + name + ".tif"
    with rasterio.Env(GDAL_CACHEMAX=1024):
        with rasterio.open(src_path) as src:
            print(name, src.width, src.height, src.dtypes, src.nodata, src.block_shapes[0], src.compression, flush=True)
            prof = src.profile.copy()
            prof.update(driver="GTiff", compress="deflate", predictor=3 if src.dtypes[0].startswith("float") else 2,
                        tiled=True, blockxsize=512, blockysize=512, BIGTIFF="YES", sparse_ok=True)
            step = 4096
            with rasterio.open(dst + ".part", "w", **prof) as out:
                for r in range(0, src.height, step):
                    win = Window(0, r, src.width, min(step, src.height - r))
                    out.write(src.read(1, window=win), 1, window=win)
                    if (r // step) % 5 == 0:
                        print(f"  rows {r}/{src.height}", flush=True)
    os.replace(dst + ".part", dst)
    print("done", dst, os.path.getsize(dst))


if __name__ == "__main__":
    for g in (sys.argv[1:] or ["general"]):
        for z in glob.glob(os.path.join(D, f"idn_{g}_2020_geotiff.zip")):
            convert(z)
