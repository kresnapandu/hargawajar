"""JRC / CEMS-GloFAS Global River Flood Hazard Maps v2.1.2 - 10x10 degree tiles over Indonesia.

Source: https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/
Per tile: water depth (m) for RP 10,20,50,75,100,200,500 (+ reclass), permanent water
bodies and spurious-depth mask. Tiles are chosen from tile_extents.geojson.
3 parallel streams, >= 1 s between request starts. Resumable (Range-continues .part files).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import (LAKE, LAT_MAX, LAT_MIN, LON_MAX, LON_MIN,  # noqa: E402
                                    fetch, fetch_many)

BASE = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard"
RPS = [10, 20, 50, 75, 100, 200, 500]
OUT = LAKE / "jrc_glofas_flood"

if __name__ == "__main__":
    for f in ["tile_extents.geojson", "README.txt", "CHANGELOG.txt", "copyright.txt"]:
        fetch(f"{BASE}/{f}", OUT / f, min_interval=1.0)
    tiles = []
    for ft in json.load(open(OUT / "tile_extents.geojson"))["features"]:
        xs = [p[0] for p in ft["geometry"]["coordinates"][0]]
        ys = [p[1] for p in ft["geometry"]["coordinates"][0]]
        if max(xs) > LON_MIN and min(xs) < LON_MAX and max(ys) > LAT_MIN and min(ys) < LAT_MAX:
            tiles.append(f"ID{ft['properties']['id']}_{ft['properties']['name']}")
    print(len(tiles), "tiles:", tiles)
    # Priority order (the JRC server is slow, ~0.1-0.5 MB/s): Java/Sumatra tiles first,
    # RP100 and RP10 depth first, masks next, reclass rasters last.
    tiles.sort(key=lambda t: (not t.startswith(("ID212_", "ID221_")), t))
    jobs = []
    for rp in [100, 10, 500, 50, 20, 200, 75]:
        for t in tiles:
            n = f"{t}_RP{rp}_depth.tif"
            jobs.append((f"{BASE}/RP{rp}/{n}", OUT / f"RP{rp}" / n))
    for t in tiles:
        n = f"{t}_permanent_water.tif"
        jobs.append((f"{BASE}/Permanent_WaterBodies/{n}", OUT / "Permanent_WaterBodies" / n))
        n = f"{t}_spurious_depth_areas.tif"
        jobs.append((f"{BASE}/Spurious_Depths/{n}", OUT / "Spurious_Depths" / n))
    for rp in RPS:
        for t in tiles:
            n = f"{t}_RP{rp}_depth_reclass.tif"
            jobs.append((f"{BASE}/RP{rp}/{n}", OUT / f"RP{rp}" / n))
    print(fetch_many(jobs, workers=3, min_interval=1.0, manifest=OUT / "manifest.csv",
                     label="JRC-flood"))
