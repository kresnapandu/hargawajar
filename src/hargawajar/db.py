"""Raw listing storage in SQLite (a crawl can be resumed at any time)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS frontier (
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    listing_type TEXT,
    property_type TEXT,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | done | gone | error
    tries INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_frontier_status ON frontier(source, status);

CREATE TABLE IF NOT EXISTS listings (
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    listing_type TEXT NOT NULL,     -- jual (sale) | sewa (rent)
    property_type TEXT NOT NULL,    -- rumah (house) | apartemen | ruko (shophouse) | tanah (land)
    title TEXT,
    price REAL,                     -- rupiah; rents normalised to per year
    rent_period TEXT,
    land_area REAL,
    building_area REAL,
    bedrooms REAL,
    bathrooms REAL,
    floors REAL,
    certificate TEXT,
    furnishing TEXT,
    electricity REAL,
    province TEXT,
    city TEXT,
    district TEXT,
    subdistrict TEXT,
    lat REAL,
    lon REAL,
    geo_precision TEXT,             -- listing | subdistrict | district
    city_lat REAL,
    city_lon REAL,
    posted_at TEXT,
    on_market INTEGER,
    description TEXT,
    scraped_at TEXT NOT NULL
);
"""

LISTING_COLS = [
    "url", "source", "listing_type", "property_type", "title", "price", "rent_period",
    "land_area", "building_area", "bedrooms", "bathrooms", "floors", "certificate",
    "furnishing", "electricity", "province", "city", "district", "subdistrict",
    "lat", "lon", "geo_precision", "city_lat", "city_lon", "posted_at", "on_market",
    "description", "scraped_at",
]


def connect(path=DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=60)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


@contextmanager
def session(path=DB_PATH):
    con = connect(path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def upsert_listing(con: sqlite3.Connection, row: dict) -> None:
    cols = ",".join(LISTING_COLS)
    marks = ",".join("?" for _ in LISTING_COLS)
    con.execute(
        f"INSERT OR REPLACE INTO listings ({cols}) VALUES ({marks})",
        [row.get(c) for c in LISTING_COLS],
    )
