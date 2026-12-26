"""Build the Indonesia tile index for Open Buildings 2.5D Temporal from the public manifests.
Downloads manifests (resumable) for UTM zones 46-54 N/S, keeps tiles whose footprint intersects the
Indonesia bbox, writes data/lake/google_buildings/temporal/tiles_index.csv
(one row per tile x year: region, epsg, x0, y0 (top-left, metres), width, height, scale, year, uri)."""
from pathlib import Path
import os, sys, json, csv, re, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from google_buildings_list import listing
ROOT = str(Path(__file__).resolve().parents[2] / "data/lake/google_buildings/temporal")
MAN = os.path.join(ROOT, "manifests")
BUCKET = "open-buildings-temporal-data"
UA = {"User-Agent": "hargawajar-research/0.1"}
BBOX = (94.5, -11.5, 141.5, 6.5)
ZONES = {f"{h}{z}" for h in ("326", "327") for z in range(46, 55)}

def region_of(lon, lat):
    """Priority region label from tile centre (rough boxes, ordered)."""
    if 105.0 <= lon <= 114.65 and -8.9 <= lat <= -5.8: return "1_java"
    if 114.4 <= lon <= 115.75 and -8.9 <= lat <= -8.0: return "2_bali"
    if lon < 109.0 and not (lon > 107.5 and lat < 0 and lat > -4): return "3_sumatra"
    if 118.7 <= lon <= 125.3 and -6.0 <= lat <= 2.0 and not (lon < 119.2 and lat > 0.9): return "4_sulawesi"
    if 108.5 <= lon <= 119.0 and -4.3 <= lat <= 4.5: return "5_kalimantan"
    return "6_rest"

def fetch(name, size):
    dst = os.path.join(MAN, os.path.basename(name))
    if os.path.exists(dst) and os.path.getsize(dst) == size: return dst
    url = f"https://storage.googleapis.com/{BUCKET}/" + urllib.parse.quote(name)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r:
                data = r.read()
            if len(data) != size: raise IOError("short read")
            with open(dst + ".part", "wb") as f: f.write(data)
            os.replace(dst + ".part", dst); return dst
        except Exception as e:
            if attempt == 5: raise
            time.sleep(2 * (attempt + 1))

def main():
    os.makedirs(MAN, exist_ok=True)
    todo = []
    for name, size in listing(BUCKET, "v1/manifests/"):
        m = re.search(r"/([0-9a-f]+)_EPSG_(\d+)_(\d{4})_06_30\.json$", name)
        if m and m.group(2) in ZONES: todo.append((name, size))
    print("manifests to use:", len(todo), flush=True)
    with ThreadPoolExecutor(8) as ex: paths = list(ex.map(lambda t: fetch(*t), todo))
    rows = []; tf = {}
    for p in sorted(paths):
        m = re.search(r"([0-9a-f]+)_EPSG_(\d+)_(\d{4})_06_30\.json$", p)
        tok, epsg, year = m.group(1), int(m.group(2)), int(m.group(3))
        d = json.load(open(p))
        prefix = d["uriPrefix"].replace(f"gs://{BUCKET}/", "")
        t = tf.setdefault(epsg, Transformer.from_crs(epsg, 4326, always_xy=True))
        for ts in d["tilesets"]:
            for s in ts["sources"]:
                a, dim = s["affineTransform"], s["dimensions"]
                x0, y0 = a["translateX"], a["translateY"]
                w, h = dim["width"], dim["height"]
                x1, y1 = x0 + w * a["scaleX"], y0 + h * a["scaleY"]
                lons, lats = t.transform([x0, x1, x0, x1, (x0 + x1) / 2], [y0, y0, y1, y1, (y0 + y1) / 2])
                if max(lons[:4]) < BBOX[0] or min(lons[:4]) > BBOX[2] or max(lats[:4]) < BBOX[1] or min(lats[:4]) > BBOX[3]:
                    continue
                rows.append((region_of(lons[4], lats[4]), epsg, x0, y0, w, h, a["scaleX"], year, tok,
                             round(lons[4], 5), round(lats[4], 5), prefix + s["uris"][0]))
    rows.sort()
    out = os.path.join(ROOT, "tiles_index.csv")
    with open(out, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow("region epsg x0 y0 width height scale year manifest_token lon_c lat_c object".split())
        w.writerows(rows)
    print("rows", len(rows), "->", out)
if __name__ == "__main__": main()
