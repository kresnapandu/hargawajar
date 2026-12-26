"""WRI Aqueduct Floods Hazard Maps v2 (riverine + coastal inundation depth, global, ~1 km).

Source: https://aqueduct.wridata.org/AqueductFloods20/index.html  (public S3 website)
Files are GLOBAL GeoTIFFs (30 arc-second, float32, inundation depth in metres).

Default subset (return periods 10 and 100 years):
  riverine: historical (WATCH 1980) + RCP8.5 2050 and 2080 for all 5 GCMs
  coastal : historical + RCP8.5 2050 and 2080, each with and without subsidence
            (median sea-level-rise projection = files without a `_perc_` suffix)
Edit RPS / YEARS / SCENARIOS to fetch more (index.html lists all 689 files).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, fetch_many  # noqa: E402

BASE = "https://aqueduct.wridata.org/AqueductFloods20"
RPS = [10, 100]
YEARS = [2050, 2080]
SCENARIOS = ["rcp8p5"]
GCMS = ["00000NorESM1-M", "0000GFDL-ESM2M", "0000HadGEM2-ES", "00IPSL-CM5A-LR",
        "MIROC-ESM-CHEM"]
OUT = LAKE / "aqueduct_floods"

if __name__ == "__main__":
    names = ["index.html", "_Aqueduct_Floods_Data_Dictionary.xlsx"]
    for rp in RPS:
        names.append(f"inunriver_historical_000000000WATCH_1980_rp{rp:05d}.tif")
        for sub in ("wtsub", "nosub"):
            names.append(f"inuncoast_historical_{sub}_hist_rp{rp:04d}_0.tif")
        for sc in SCENARIOS:
            for y in YEARS:
                for g in GCMS:
                    names.append(f"inunriver_{sc}_{g}_{y}_rp{rp:05d}.tif")
                for sub in ("wtsub", "nosub"):
                    names.append(f"inuncoast_{sc}_{sub}_{y}_rp{rp:04d}_0.tif")
    jobs = [(f"{BASE}/{n}", OUT / n) for n in names]
    print(fetch_many(jobs, workers=3, manifest=OUT / "manifest.csv", label="Aqueduct"))
