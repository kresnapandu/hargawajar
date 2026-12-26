"""Open Buildings 2.5D Temporal v1 -> ~64 m annual aggregates for Indonesia (2016-2023).

Full-resolution tiles are 25000x25000 px @ 0.5 m, float32, up to 1.6 GB each (~12+ TB for the
Indonesia bbox), so nothing is downloaded whole. Every source GeoTIFF carries internal AVERAGE
overviews (verified against a full-res aggregation: totals agree to <0.4 %), so we read only the
factor-128 overview (196x196 px, 63.776 m) of each band with HTTP range requests (/vsicurl).

Output: data/lake/google_buildings/temporal/agg64m/<region>/<s2cell>_<tile>.tif
  EPSG = source UTM zone, 196x196, 24 float32 bands = 3 variables x 8 years (band descriptions set):
    presence_<year> : mean building_presence (model confidence 0..1) over the cell
    count_<year>    : fractional building count summed over the cell (buildings per 63.776 m cell)
    height_<year>   : mean building_height in metres over ALL 0.5 m pixels of the cell (non-building = 0)
  NaN = no data / year missing. Tiles with zero presence in every year are not written, only logged.
Progress log (resume key): agg64m/_done.csv   (tile_key,status,region,epsg,x0,y0,path)

Usage: python google_buildings_temporal_agg.py [--regions 1_java,2_bali] [--limit N] [--procs 6]
Resumable: re-run the same command; finished tiles are skipped. Needs tiles_index.csv
(google_buildings_temporal_index.py)."""
from pathlib import Path
import os, sys, csv, argparse, time, threading
os.environ.update({
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_HTTP_USERAGENT": "hargawajar-research/0.1", "GDAL_HTTP_MAX_RETRY": "6",
    "GDAL_HTTP_RETRY_DELAY": "3", "GDAL_HTTP_TIMEOUT": "120", "VSI_CACHE": "FALSE",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES", "GDAL_NUM_THREADS": "1"})
import numpy as np
ROOT = str(Path(__file__).resolve().parents[2] / "data/lake/google_buildings/temporal")
OUT = os.path.join(ROOT, "agg64m")
BASE = "/vsicurl/https://storage.googleapis.com/open-buildings-temporal-data/"
YEARS = list(range(2016, 2024))
FACTOR = 128
CONST_TILE_BYTES = 10305077   # object size of a source GeoTIFF with no buildings at all (334/334 checked tiles were empty)
SRC_BANDS = {"count": 1, "height": 2, "presence": 3}   # source band order: fractional_count, height, presence
VARS = ["presence", "count", "height"]

def read_year(obj):
    import rasterio
    for attempt in range(5):
        try:
            with rasterio.open(BASE + obj) as r:
                n = -(-r.width // FACTOR), -(-r.height // FACTOR)   # ceil -> overview dims (196)
                assert r.descriptions == ("building_fractional_count", "building_height", "building_presence"), r.descriptions
                assert FACTOR in r.overviews(1), r.overviews(1)
                a = r.read(out_shape=(3, n[1], n[0])).astype("float32")
                a[a == r.nodata] = np.nan
                return a, r.width, r.height
        except AssertionError: raise
        except Exception as e:
            if attempt == 4: raise
            time.sleep(3 * (attempt + 1))

def do_tile(job):
    key, region, epsg, x0, y0, objs = job
    import rasterio
    from rasterio.transform import Affine
    from concurrent.futures import ThreadPoolExecutor
    try:
        ys = [y for y in YEARS if y in objs]
        with ThreadPoolExecutor(len(ys)) as ex: res = dict(zip(ys, ex.map(lambda y: read_year(objs[y]), ys)))
        _, W, H = next(iter(res.values())); ny, nx = next(iter(res.values()))[0].shape[1:]
        cube = np.full((len(VARS) * len(YEARS), ny, nx), np.nan, "float32"); desc = []
        px_per_cell = (W / nx) * (H / ny)
        for vi, v in enumerate(VARS):
            for yi, y in enumerate(YEARS):
                desc.append(f"{v}_{y}")
                if y in res:
                    b = res[y][0][SRC_BANDS[v] - 1]
                    cube[vi * len(YEARS) + yi] = b * px_per_cell if v == "count" else b
        if not np.nanmax(np.nan_to_num(cube[:len(YEARS)])) > 0:
            return key, "empty", region, epsg, x0, y0, ""
        rel = os.path.join(region, key.replace("/", "_") + ".tif"); dst = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tr = Affine(W * 0.5 / nx, 0, x0, 0, -H * 0.5 / ny, y0)
        with rasterio.open(dst + ".part", "w", driver="GTiff", width=nx, height=ny, count=cube.shape[0],
                           dtype="float32", crs=f"EPSG:{epsg}", transform=tr, nodata=float("nan"),
                           compress="deflate", predictor=3, zlevel=6, tiled=False) as w:
            w.write(cube)
            for i, d in enumerate(desc, 1): w.set_band_description(i, d)
            w.update_tags(source="Google Open Buildings 2.5D Temporal v1 (CC BY 4.0 / ODbL 1.0)",
                          method=f"internal average overview factor {FACTOR}", years_present=",".join(map(str, ys)))
        os.replace(dst + ".part", dst)
        return key, "ok", region, epsg, x0, y0, rel
    except Exception as e:
        return key, "error:" + repr(e)[:200], region, epsg, x0, y0, ""

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--regions"); ap.add_argument("--limit", type=int)
    ap.add_argument("--procs", type=int, default=6); ap.add_argument("--near", help="lon,lat: only tiles containing this point")
    a = ap.parse_args()
    import pandas as pd
    from multiprocessing import Pool
    os.makedirs(OUT, exist_ok=True)
    d = pd.read_csv(os.path.join(ROOT, "tiles_index.csv"))
    if a.regions: d = d[d.region.isin(a.regions.split(","))]
    d["key"] = d.object.str.replace(r"^v1/geotiffs/([0-9a-f]+)_\d{4}_06_30/(.+)\.tif$", r"\1/\2", regex=True)
    if a.near:
        from pyproj import Transformer
        lon, lat = map(float, a.near.split(",")); keep = []
        for epsg, g in d.groupby("epsg"):
            x, y = Transformer.from_crs(4326, int(epsg), always_xy=True).transform(lon, lat)
            keep.append(g[(g.x0 <= x) & (g.x0 + g.width * g.scale > x) & (g.y0 >= y) & (g.y0 - g.height * g.scale < y)])
        d = pd.concat(keep)
    log = os.path.join(OUT, "_done.csv"); done = set()
    if os.path.exists(log):
        with open(log, newline="") as f:
            done = {r[0] for r in csv.reader(f) if r and not r[1].startswith("error")}
    jobs = []; presized = []
    for (region, key), g in d.sort_values(["region", "key"]).groupby(["region", "key"], sort=True):
        if key in done: continue
        r0 = g.iloc[0]
        if "size" in g and (g["size"] == CONST_TILE_BYTES).all():   # constant (all-zero) source tile in every year
            presized.append((key, "empty", region, int(r0.epsg), float(r0.x0), float(r0.y0), "")); continue
        jobs.append((key, region, int(r0.epsg), float(r0.x0), float(r0.y0), dict(zip(g.year, g.object))))
    if a.limit: jobs = jobs[:a.limit]
    print(f"{len(done)} tiles already done, {len(jobs)} to do", flush=True)
    t0 = time.time(); n = {"ok": 0, "empty": 0, "error": 0}; consec_err = 0
    with Pool(a.procs) as pool, open(log, "a", newline="") as f:
        w = csv.writer(f)
        if not a.limit: w.writerows(presized); f.flush(); print(len(presized), "tiles logged empty by size", flush=True)
        for i, r in enumerate(pool.imap(do_tile, jobs, chunksize=1), 1):
            w.writerow(r); f.flush(); k = r[1].split(":")[0]; n[k] += 1
            consec_err = consec_err + 1 if k == "error" else 0
            if k == "error": print(r[0], r[1], flush=True)
            if consec_err >= 40:
                print("40 consecutive errors - stopping (blocked or offline?)", flush=True); pool.terminate(); break
            if i % 200 == 0 or i == len(jobs):
                print(f"{i}/{len(jobs)} {n} last={r[2]} {time.time()-t0:.0f}s", flush=True)
    print("FINISHED", n)
if __name__ == "__main__": main()
