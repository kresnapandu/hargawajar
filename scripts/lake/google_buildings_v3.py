"""Download Google Open Buildings v3 (points + polygons, S2 level-4 gzip CSV shards) for every S2
level-4 cell intersecting the Indonesia bbox. Resumable (.part + size check).
Usage: python google_buildings_v3.py [points|polygons|both]   (default both)"""
from pathlib import Path
import os, sys, re, time, urllib.request
import s2sphere as s2
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from google_buildings_list import listing
ROOT = str(Path(__file__).resolve().parents[2] / "data/lake/google_buildings/v3")
BUCKET = "open-buildings-data"
UA = {"User-Agent": "hargawajar-research/0.1"}

def indonesia_tokens():
    rc = s2.RegionCoverer(); rc.min_level = rc.max_level = 4; rc.max_cells = 10000
    rect = s2.LatLngRect.from_point_pair(s2.LatLng.from_degrees(-11.5, 94.5), s2.LatLng.from_degrees(6.5, 141.5))
    return {c.to_token() for c in rc.get_covering(rect)}

def download(name, size, dst):
    if os.path.exists(dst) and os.path.getsize(dst) == size: return False
    url = f"https://storage.googleapis.com/{BUCKET}/{name}"
    for attempt in range(8):
        try:
            part = dst + ".part"
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if have > size: os.remove(part); have = 0
            if have < size:
                req = urllib.request.Request(url, headers={**UA, "Range": f"bytes={have}-"})
                with urllib.request.urlopen(req, timeout=120) as r, open(part, "ab") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b: break
                        f.write(b)
            if os.path.getsize(part) != size: raise IOError("size mismatch")
            os.replace(part, dst); return True
        except Exception as e:
            print("retry", name, e, flush=True); time.sleep(5 * (attempt + 1))
    raise SystemExit(f"failed {name}")

def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    toks = indonesia_tokens()
    for v in (("points", "polygons") if which == "both" else (which,)):
        out = os.path.join(ROOT, f"{v}_s2_level_4_gzip"); os.makedirs(out, exist_ok=True)
        items = [(n, s) for n, s in listing(BUCKET, f"v3/{v}_s2_level_4_gzip/")
                 if (m := re.search(r"/([0-9a-f]+)_buildings\.csv\.gz$", n)) and m.group(1) in toks]
        print(v, len(items), "files", round(sum(s for _, s in items) / 1e9, 2), "GB", flush=True)
        for n, s in sorted(items, key=lambda t: t[1]):
            new = download(n, s, os.path.join(out, os.path.basename(n)))
            print(("got " if new else "have ") + n, s, flush=True)
    print("ALL DONE")
if __name__ == "__main__": main()
