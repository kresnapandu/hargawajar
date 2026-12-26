"""Shared file locations and constants."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("HARGAWAJAR_HOME", Path(__file__).resolve().parents[2]))
DATA = ROOT / "data"
DB_PATH = DATA / "listings.sqlite"
CACHE = DATA / "cache"
OVERPASS_CACHE = CACHE / "overpass"
GEOCODE_CACHE = CACHE / "geocode.sqlite"
WORLDPOP_TIF = DATA / "reference" / "idn_ppp_2020_1km.tif"
FEATURES_PARQUET = DATA / "features.parquet"
MODEL_DIR = DATA / "model"

# Honest crawler identity; contains no personal data.
USER_AGENT = "hargawajar-research/0.1 (property valuation research crawler)"

# Minimum delay between requests per host (seconds). Rumah123 asks for Crawl-Delay: 5.
HOST_DELAY = {
    "www.pinhome.id": 1.0,
    "www.rumah123.com": 5.0,
    "overpass-api.de": 2.0,
    "nominatim.openstreetmap.org": 1.1,
}
DEFAULT_DELAY = 2.0

# Stored values keep the Indonesian market terms used by the portals:
# rumah = house, apartemen = apartment, ruko = shophouse, tanah = land; jual = sale, sewa = rent.
PROPERTY_TYPES = ["rumah", "apartemen", "ruko", "tanah"]
LISTING_TYPES = ["jual", "sewa"]

for _p in (DATA, CACHE, OVERPASS_CACHE, MODEL_DIR, WORLDPOP_TIF.parent):
    _p.mkdir(parents=True, exist_ok=True)
