"""Copernicus DEM GLO-30 (and optionally GLO-90) 1x1 degree COG tiles for Indonesia.

Source: public AWS Open Data buckets (anonymous HTTPS)
  https://copernicus-dem-30m.s3.amazonaws.com/  (GLO-30, 1 arc-second)
  https://copernicus-dem-90m.s3.amazonaws.com/  (GLO-90, 3 arc-second)
Ocean-only tiles do not exist (404 -> recorded as 'missing').

Usage: python hazard_terrain_copdem.py [30|90|both]   (default: both)
Resumable: complete files are skipped.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, deg_tiles, ew, fetch_many, ns  # noqa: E402


def jobs(res: int):
    arc = {30: "10", 90: "30"}[res]
    out = LAKE / f"copdem_glo{res}"
    for lat, lon in deg_tiles(1):
        name = f"Copernicus_DSM_COG_{arc}_{ns(lat)}_00_{ew(lon)}_00_DEM"
        yield (f"https://copernicus-dem-{res}m.s3.amazonaws.com/{name}/{name}.tif",
               out / f"{name}.tif")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    for res in ([30, 90] if which == "both" else [int(which)]):
        j = list(jobs(res))
        c = fetch_many(j, workers=12, manifest=LAKE / f"copdem_glo{res}" / "manifest.csv",
                       label=f"GLO-{res}")
        print(f"GLO-{res} done: {c}")
