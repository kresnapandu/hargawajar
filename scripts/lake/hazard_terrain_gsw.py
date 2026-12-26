"""JRC Global Surface Water v1.4 (1984-2021), 10x10 degree tiles over Indonesia.

Source: https://storage.googleapis.com/global-surface-water/downloads2021/<product>/
        <product>_<lon>E_<lat>{N|S}v1_4_2021.tif   (tile named by its NW corner)
Products: occurrence, change, seasonality, recurrence, transitions, extent.
Resumable.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, fetch_many  # noqa: E402

BASE = "https://storage.googleapis.com/global-surface-water/downloads2021"
PRODUCTS = ["occurrence", "change", "seasonality", "recurrence", "transitions", "extent"]
LONS = [90, 100, 110, 120, 130, 140]          # W edge
LATS = ["10N", "0N", "10S"]                   # N edge: 0..10N, -10..0, -20..-10
OUT = LAKE / "jrc_gsw"

if __name__ == "__main__":
    jobs = []
    for p in PRODUCTS:
        for lo in LONS:
            for la in LATS:
                n = f"{p}_{lo}E_{la}v1_4_2021.tif"
                jobs.append((f"{BASE}/{p}/{n}", OUT / p / n))
    print(fetch_many(jobs, workers=6, manifest=OUT / "manifest.csv", label="GSW"))
