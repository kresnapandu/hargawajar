"""Property attributes from title + description using keyword rules (no API, no cost).

The patterns are Indonesian because the ads are. Produces the same columns as extract.py (the
Claude version), so the two are interchangeable: Claude results, when present, override the rules.
"""
from __future__ import annotations

import re
import sqlite3

import pandas as pd

from .config import DB_PATH
from .sources import EXTRA_DB

NUM = r"(\d+(?:[.,]\d+)?)"


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


def _first(rules: list[tuple[str, re.Pattern]], text: str, default: str = "not_stated") -> str:
    for label, pat in rules:
        if pat.search(text):
            return label
    return default


def _number(pat: re.Pattern, text: str, lo: float, hi: float) -> float | None:
    m = pat.search(text)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", "."))
    except ValueError:
        return None
    return v if lo <= v <= hi else None


ROAD = [
    ("main_road", _rx(r"pinggir jalan|tepi jalan|jalan raya|jl\.? ?raya|jalan utama|main road|jalan protokol")),
    ("2_cars", _rx(r"(2|dua) ?mobil|papasan|jalan lebar|\brow ?\d|lebar jalan ?[5-9]|lebar jalan ?1\d")),
    ("1_car", _rx(r"(1|satu) ?mobil")),
    ("alley_motorbike", _rx(r"\bgang\b|\bgg\.? |(1|satu) ?motor|motor saja|akses motor")),
]
CONDITION = [
    ("land_value_only", _rx(r"hitung tanah|dihitung tanah|bangunan tua|rumah tua|harga tanah saja")),
    ("needs_renovation", _rx(r"(perlu|butuh) (renovasi|perbaikan|renov)|kondisi rusak|rumah rusak")),
    ("new", _rx(r"brand ?new|baru gres|\bgress?\b|rumah baru|bangunan baru|baru jadi|baru selesai dibangun")),
    ("renovated", _rx(r"(baru |habis |sudah )?direnovasi|baru renov|full renov|renovasi total")),
    ("move_in_ready", _rx(r"siap huni|terawat|move in ready")),
]
USAGE = [
    ("warehouse_industrial", _rx(r"gudang|pabrik|kawasan industri|\bworkshop\b")),
    ("boarding_rental", _rx(r"\bkos\b|\bkost\b|kos-kosan|kontrakan|rumah kos|kamar kos")),
    ("business", _rx(r"cocok (untuk )?usaha|untuk usaha|cocok kantor|cocok bisnis|komersial|tempat usaha")),
]
CERT = [
    ("freehold", _rx(r"\bshm\b|hak milik")), ("right_to_build", _rx(r"\bhgb\b|hak guna bangunan")),
    ("strata", _rx(r"strata|\bshmsrs\b|sertifikat (hak )?milik satuan")), ("sale_deed", _rx(r"\bajb\b")),
    ("customary", _rx(r"girik|letter c")), ("presale_agreement", _rx(r"\bppjb\b")),
]
FURNISH = [
    ("semi", _rx(r"semi ?furnish")), ("full", _rx(r"full ?furnish|fully ?furnish|\bfurnished\b")),
    ("unfurnished", _rx(r"unfurnish|non ?furnish|kosongan")),
]
CORNER = _rx(r"\bhook\b|\bhoek\b|\bpojok\b|\bsudut\b")
DISTRESS = _rx(r"butuh uang|\bbu\b|jual cepat|dijual cepat|turun harga|harga miring|"
               r"di ?bawah (harga )?(pasar|njop)|cepat laku|harus laku|murah banget")
CLUSTER = _rx(r"cluster|one ?gate|security 24|keamanan 24|satpam 24|perumahan elit")
POOL_PRIVATE = _rx(r"private pool|kolam renang (pribadi|sendiri)")
POOL_ANY = _rx(r"kolam renang|swimming pool|\bpool\b")
LEASE = _rx(r"leasehold|lease ?hold|hak sewa")
ROAD_WIDTH = _rx(r"(?:lebar jalan|\brow|jalan depan)\s*[:±]?\s*" + NUM + r"\s*m")
FRONTAGE = _rx(r"lebar (?:muka|depan)\s*[:±]?\s*" + NUM)
DIMENSION = _rx(NUM + r"\s*[x×]\s*" + NUM + r"\s*m")
YEAR = _rx(r"(?:dibangun|bangun|tahun bangun|thn bangun|built)\s*(?:tahun|thn|th\.?|in)?\s*(19[5-9]\d|20[0-2]\d)")
LAND_AREA = _rx(r"\blt\s*[:=]?\s*" + NUM)
BUILDING_AREA = _rx(r"\blb\s*[:=]?\s*" + NUM)
BEDROOMS = _rx(NUM + r"\s*(?:kt\b|kamar tidur|bedroom|br\b)")
FLOORS = _rx(NUM + r"\s*(?:lantai|lt\.? ?(?=\s|$)|floors?\b)")


def extract(title: str | None, description: str | None, property_type: str | None = None) -> dict:
    t = f"{title or ''} \n {description or ''}"
    frontage = _number(FRONTAGE, t, 2, 100)
    if frontage is None:
        frontage = _number(DIMENSION, t, 2, 100)
    pool = bool(POOL_PRIVATE.search(t)) or (property_type == "house" and bool(POOL_ANY.search(t)))
    year = YEAR.search(t)
    return {
        "road_access": _first(ROAD, t), "condition": _first(CONDITION, t),
        "usage": _first(USAGE, t), "certificate": _first(CERT, t), "furnishing": _first(FURNISH, t),
        "road_width_m": _number(ROAD_WIDTH, t, 1, 60), "frontage_m": frontage,
        "land_area_m2": _number(LAND_AREA, t, 10, 1_000_000), "building_area_m2": _number(BUILDING_AREA, t, 10, 1_000_000),
        "year_built": int(year.group(1)) if year else None,
        "bedrooms": _number(BEDROOMS, t, 1, 30), "floors": _number(FLOORS, t, 1, 60),
        "corner_lot": bool(CORNER.search(t)), "distressed": bool(DISTRESS.search(t)),
        "in_cluster": bool(CLUSTER.search(t)), "pool": pool, "leasehold": bool(LEASE.search(t)),
    }


def load() -> pd.DataFrame:
    """Rule-based attributes for every listing; Claude results (if any) override them."""
    with sqlite3.connect(DB_PATH, timeout=60) as con:
        rows = con.execute("SELECT url, title, description, property_type FROM listings").fetchall()
    if EXTRA_DB.exists():
        with sqlite3.connect(EXTRA_DB, timeout=60) as con:
            rows += con.execute("SELECT url, title, description, property_type FROM listings").fetchall()
    out = pd.DataFrame([{"url": u, **extract(t, d, p)} for u, t, d, p in rows if d or t])
    try:
        from .extract import load as load_claude

        claude = load_claude()
    except Exception:
        claude = pd.DataFrame()
    if not claude.empty:
        out = pd.concat([claude, out[~out["url"].isin(claude["url"])]], ignore_index=True)
    return out
