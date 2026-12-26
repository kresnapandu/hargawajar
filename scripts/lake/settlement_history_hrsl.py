"""Download Meta (Data for Good) / CIESIN High Resolution Settlement Layer population for Indonesia
from pathlib import Path
from HDX (dataset `indonesia-high-resolution-population-density-maps-demographic-estimates`).

1 arc-second (~30 m) GeoTIFF, people per pixel, single epoch (2020 estimates). Resource URLs are
resolved through the public HDX CKAN API (no key). Resumable (`.part` + Range, size check).

Usage:
  python settlement_history_hrsl.py          # general population geotiff only (187 MB)
  python settlement_history_hrsl.py --all    # + men/women/children/youth/elderly geotiffs (~1.3 GB)
  python settlement_history_hrsl.py --convert  # also write a compressed, tiled float32 copy

NOTE: the tif inside each zip is UNCOMPRESSED float64 (idn_general_2020.tif = 87.7 GB). Do not unzip it.
`--convert` streams it out of the zip (GDAL /vsizip, sequential strips) into
`<name>_deflate_f32.tif` (float32, DEFLATE, 512 px tiles, nodata NaN; a few hundred MB).
"""
import argparse
import os
import sys
import time

import requests

API = "https://data.humdata.org/api/3/action/package_show?id=indonesia-high-resolution-population-density-maps-demographic-estimates"
UA = {"User-Agent": "hargawajar-research/0.1"}
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history/hrsl_meta")


def convert(zpath):
    import zipfile
    import rasterio
    from rasterio.windows import Window
    out = zpath[:-len("_geotiff.zip")] + "_deflate_f32.tif"
    if os.path.exists(out):
        print("have", os.path.basename(out))
        return
    inner = [i.filename for i in zipfile.ZipFile(zpath).infolist() if i.filename.lower().endswith(".tif")][0]
    with rasterio.open(f"/vsizip/{zpath}/{inner}") as s:
        prof = s.profile.copy()
        prof.update(driver="GTiff", dtype="float32", compress="deflate", predictor=3, tiled=True, blockxsize=512,
                    blockysize=512, nodata=float("nan"), BIGTIFF="YES")
        with rasterio.open(out + ".part", "w", **prof) as d:
            step = 2048  # multiple of 512 so output tiles are written once, input read strictly forward
            for r0 in range(0, s.height, step):
                h = min(step, s.height - r0)
                a = s.read(1, window=Window(0, r0, s.width, h)).astype("float32")
                d.write(a, 1, window=Window(0, r0, s.width, h))
                if (r0 // step) % 4 == 0:
                    print(f"  convert rows {r0 + h}/{s.height}", flush=True)
    os.replace(out + ".part", out)
    print("ok", os.path.basename(out), os.path.getsize(out), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--convert", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    r = requests.get(API, headers=UA, timeout=60)
    if r.status_code in (403, 429):
        sys.exit(f"BLOCKED {r.status_code}")
    res = r.json()["result"]["resources"]
    want = [x for x in res if x["name"].endswith("_geotiff.zip") and (a.all or "general" in x["name"])]
    for x in want:
        dest = os.path.join(OUT, x["name"])
        total = int(x["size"])
        if os.path.exists(dest) and os.path.getsize(dest) == total:
            print("have", x["name"])
            if a.convert:
                convert(dest)
            continue
        part = dest + ".part"
        for attempt in range(8):
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if have < total:
                time.sleep(1)
                try:
                    with requests.get(x["url"], headers={**UA, **({"Range": f"bytes={have}-"} if have else {})},
                                      stream=True, timeout=(30, 120)) as g:
                        if g.status_code in (403, 429):
                            sys.exit(f"BLOCKED {g.status_code} {x['url']}")
                        g.raise_for_status()
                        with open(part, "ab" if (have and g.status_code == 206) else "wb") as f:
                            for c in g.iter_content(1 << 18):
                                f.write(c)
                except (requests.RequestException, OSError) as ex:
                    print("  retry", attempt + 1, ex, flush=True)
                    time.sleep(5 * (attempt + 1))
                    continue
            if os.path.getsize(part) == total:
                os.replace(part, dest)
                print("ok", x["name"], total, flush=True)
                if a.convert:
                    convert(dest)
                break
        else:
            raise RuntimeError("failed " + x["url"])


if __name__ == "__main__":
    main()
