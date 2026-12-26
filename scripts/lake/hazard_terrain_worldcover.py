"""ESA WorldCover 10 m land cover, 2020 (v100) and 2021 (v200), 3x3 degree COG tiles, Indonesia.

Source: public AWS bucket s3://esa-worldcover (eu-central-1), anonymous HTTPS.
Tile name = SW corner on a 3-degree grid, e.g. ESA_WorldCover_10m_2021_v200_S09E105_Map.tif
Ocean-only tiles do not exist (404/403 -> 'missing').

Usage: python hazard_terrain_worldcover.py [2020|2021|both]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, deg_tiles, ew, fetch_many, ns  # noqa: E402

BASE = "https://esa-worldcover.s3.eu-central-1.amazonaws.com"
VER = {2020: "v100", 2021: "v200"}


def jobs(year: int):
    v = VER[year]
    out = LAKE / f"worldcover_{year}"
    for lat, lon in deg_tiles(3):
        name = f"ESA_WorldCover_10m_{year}_{v}_{ns(lat)}{ew(lon)}_Map.tif"
        yield f"{BASE}/{v}/{year}/map/{name}", out / name


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    for y in ([2021, 2020] if which == "both" else [int(which)]):
        j = list(jobs(y))
        c = fetch_many(j, workers=8, manifest=LAKE / f"worldcover_{y}" / "manifest.csv",
                       label=f"WorldCover{y}")
        print(f"WorldCover {y} done: {c}")
