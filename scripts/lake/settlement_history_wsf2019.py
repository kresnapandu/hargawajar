"""Download DLR World Settlement Footprint 2019 (10 m binary settlement mask, Sentinel-1/2) tiles
covering Indonesia. Extends the WSF-Evolution 1985-2015 series with a 2019 state.

Source: https://download.geoservice.dlr.de/WSF2019/files/WSF2019_v1_<lon>_<lat>.tif
(2x2 degree tiles + 0.1 degree buffer, named by lower-left corner; EPSG:4326; 255 = settlement, 0 = other).
Resumable (reuses the fetch logic of settlement_history_wsf_evolution.py).
Usage: python settlement_history_wsf2019.py [--list]
"""
from pathlib import Path
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import settlement_history_wsf_evolution as w  # noqa: E402

BASE = "https://download.geoservice.dlr.de/WSF2019/files/"
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history/wsf2019/tiles")


def main():
    os.makedirs(OUT, exist_ok=True)
    html = w.get(BASE).text
    names = []
    for n in sorted(set(re.findall(r"WSF2019_v1_-?\d+_-?\d+(?=\.tif)", html))):
        lon, lat = map(int, n.split("_")[2:])
        if lon + 2 > w.LON0 and lon < w.LON1 and lat + 2 > w.LAT0 and lat < w.LAT1:
            names.append(n)
    names.sort(key=lambda n: (not (-10 <= int(n.split("_")[3]) <= -6 and 104 <= int(n.split("_")[2]) <= 116), n))
    print(f"{len(names)} tiles intersect Indonesia bbox", flush=True)
    readme = os.path.join(os.path.dirname(OUT), "WSF2019_README.txt")
    if not os.path.exists(readme):
        w.fetch(BASE + "WSF2019_README.txt", readme)
    done = 0
    for n in names:
        dest = os.path.join(OUT, n + ".tif")
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            done += 1
            continue
        if "--list" in sys.argv:
            print("MISSING", n)
            continue
        t0 = time.time()
        size = w.fetch(BASE + n + ".tif", dest)
        if size is None:
            print("404", n, flush=True)
            continue
        done += 1
        print(f"ok {n} {size / 1e6:.1f} MB ({size / 1e3 / max(time.time() - t0, 1):.0f} kB/s) [{done}/{len(names)}]", flush=True)
    print(f"done {done}/{len(names)}", flush=True)


if __name__ == "__main__":
    main()
