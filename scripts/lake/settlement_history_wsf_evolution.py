"""Download DLR World Settlement Footprint (WSF) Evolution 1985-2015 tiles covering Indonesia.

Source: https://download.geoservice.dlr.de/WSF_EVO/files/  (2x2 degree tiles named by their
lower-left corner WSFevolution_v1_<lon>_<lat>, even degrees; one uint16? GeoTIFF per tile, ~30 m,
EPSG:4326; pixel value = year (1985..2015) in which the pixel was first detected as settlement,
0 = not settlement by 2015).

Resumable: skips files whose size equals the server Content-Length; `.part` + Range resume.
Usage: python settlement_history_wsf_evolution.py [--list]
"""
from pathlib import Path
import argparse
import os
import re
import sys
import time

import requests

BASE = "https://download.geoservice.dlr.de/WSF_EVO/files/"
UA = {"User-Agent": "hargawajar-research/0.1"}
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history/wsf_evolution/tiles")
LON0, LON1, LAT0, LAT1 = 94.5, 141.5, -11.5, 6.5
_last = [0.0]


def polite():
    dt = time.time() - _last[0]
    if dt < 1.0:
        time.sleep(1.0 - dt)
    _last[0] = time.time()


def get(url, **kw):
    polite()
    r = requests.get(url, headers={**UA, **kw.pop("headers", {})}, timeout=(30, 120), **kw)
    if r.status_code in (403, 429):
        print(f"BLOCKED {r.status_code} {url} - stopping", flush=True)
        sys.exit(3)
    return r


def tiles():
    html = get(BASE).text
    out = []
    for name in sorted(set(re.findall(r"WSFevolution_v1_-?\d+_-?\d+", html))):
        lon, lat = map(int, name.split("_")[2:])
        if lon + 2 > LON0 and lon < LON1 and lat + 2 > LAT0 and lat < LAT1:
            out.append(name)
    return out


def fetch(url, dest):
    part = dest + ".part"
    for attempt in range(8):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        try:
            r = get(url, stream=True, headers={"Range": f"bytes={have}-"} if have else {})
            if r.status_code == 404:
                return None
            if r.status_code == 416:
                os.remove(part)
                continue
            r.raise_for_status()
            if have and r.status_code != 206:
                have = 0
            total = have + int(r.headers["Content-Length"])
            with open(part, "ab" if have else "wb") as f:
                for chunk in r.iter_content(1 << 18):
                    f.write(chunk)
            r.close()
            if os.path.getsize(part) == total:
                os.replace(part, dest)
                return total
        except (requests.RequestException, OSError) as ex:
            print(f"  retry {attempt + 1}: {type(ex).__name__} {ex}", flush=True)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    names = tiles()
    # Java first (lat -10..-6), then the rest
    names.sort(key=lambda n: (not (-10 <= int(n.split("_")[3]) <= -6 and 104 <= int(n.split("_")[2]) <= 116), n))
    print(f"{len(names)} tiles intersect Indonesia bbox", flush=True)
    done = 0
    for n in names:
        dest = os.path.join(OUT, n + ".tif")
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            done += 1
            continue
        if a.list:
            print("MISSING", n)
            continue
        t0 = time.time()
        size = fetch(f"{BASE}{n}/{n}.tif", dest)
        if size is None:
            print(f"404 {n}", flush=True)
            continue
        done += 1
        dt = time.time() - t0
        print(f"ok {n} {size / 1e6:.1f} MB ({size / 1e3 / max(dt, 1):.0f} kB/s) [{done}/{len(names)}]", flush=True)
    print(f"done {done}/{len(names)}", flush=True)


if __name__ == "__main__":
    main()
