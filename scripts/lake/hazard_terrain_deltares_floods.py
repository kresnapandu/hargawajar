"""Deltares Global Flood Maps v2021.06 (coastal flooding incl. sea-level rise), 90 m MERIT-DEM.

Source: Microsoft Planetary Computer public blob container
  https://deltaresfloodssa.blob.core.windows.net/floods/v2021.06/global/MERITDEM/90m/
Access needs a short-lived read-only SAS token that the Planetary Computer hands out
ANONYMOUSLY (no account / key): https://planetarycomputer.microsoft.com/api/sas/v1/token/deltares-floods
Files are GLOBAL NetCDF4 (~1.1 GB each), variable `inun` = inundation depth (m).

Default: sea level 2018 and 2050, return periods 10 and 100 years (4 files).
Usage: python hazard_terrain_deltares_floods.py [year:rp ...]   e.g. 2018:0100 2050:0250
Available years: 2018, 2050; rps: 0000 0002 0005 0010 0025 0050 0100 0250.
Other DEMs (NASADEM, LIDAR) and resolutions (1km, 5km) exist under .../global/<DEM>/<res>/.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, fetch, session  # noqa: E402

TOKEN_URL = "https://planetarycomputer.microsoft.com/api/sas/v1/token/deltares-floods"
BASE = "https://deltaresfloodssa.blob.core.windows.net/floods/v2021.06/global/MERITDEM/90m"
DEFAULT = ["2018:0010", "2018:0100", "2050:0010", "2050:0100"]
OUT = LAKE / "deltares_coastal_floods"

if __name__ == "__main__":
    token = session().get(TOKEN_URL, timeout=60).json()["token"]
    for spec in (sys.argv[1:] or DEFAULT):
        year, rp = spec.split(":")
        n = f"GFM_global_MERITDEM90m_{year}slr_rp{rp}_masked.nc"
        st, size = fetch(f"{BASE}/{n}?{token}", OUT / n, timeout=300, missing_ok=False)
        print(n, st, size, flush=True)
