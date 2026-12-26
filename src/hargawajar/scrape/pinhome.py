"""Pinhome adapter: official sitemap -> detail page -> `__UNIT_DETAIL__` JSON.

Only property attributes are stored. Agent names, phone numbers and emails are not collected.
"""
from __future__ import annotations

import gzip
import json
import re
from datetime import datetime, timezone

from .base import Fetcher, clean_text

SOURCE = "pinhome"
SITEMAP_INDEXES = [
    "https://www.pinhome.id/sitemaps/product-secondary.xml",
    "https://www.pinhome.id/sitemaps/product-rental.xml",
]
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_UNIT = re.compile(r'<script id="__UNIT_DETAIL__"[^>]*>(.*?)</script>', re.S)
_COORD = re.compile(r"\(?\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)?")

_SEGMENT = {
    "rumah-sekunder": "house",
    "apartemen-sekunder": "apartment",
    "ruko-sekunder": "shophouse",
    "tanah-residensial-sekunder": "land",
    "tanah-komersial-sekunder": "land",
}
_BUILDING = {
    "building_type.house": "house",
    "building_type.apartement": "apartment",
    "building_type.ruko": "shophouse",
    "building_type.land_residential": "land",
    "building_type.land_commercial": "land",
}
_PERIOD_MONTHS = {"daily": 1 / 30, "weekly": 7 / 30, "monthly": 1, "yearly": 12, "annually": 12}


def classify_url(url: str) -> tuple[str, str] | None:
    """(listing_type, property_type) from the URL pattern; None if the segment is not used."""
    m = re.match(r"https://www\.pinhome\.id/(dijual|disewa)/([^/]+)/", url)
    if not m or m.group(2) not in _SEGMENT:
        return None
    return ("sale" if m.group(1) == "dijual" else "rent", _SEGMENT[m.group(2)])


def iter_sitemap_urls(fetcher: Fetcher):
    for index in SITEMAP_INDEXES:
        r = fetcher.get(index)
        if r is None:
            continue
        for sm in _LOC.findall(r.text):
            # .gz files redirect to Pinhome's public bucket; robots is checked on the original URL.
            rr = fetcher.get(sm)
            if rr is None:
                continue
            raw = rr.content
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            yield from _LOC.findall(raw.decode("utf-8", "ignore"))


def _coord(value) -> tuple[float, float] | tuple[None, None]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        try:
            return float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None, None
    if isinstance(value, str):
        m = _COORD.search(value)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None, None


def _tail(value) -> str | None:
    """'property_certificate.shm' -> 'shm'."""
    if not value or not isinstance(value, str):
        return None
    return value.rsplit(".", 1)[-1]


def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _spec_map(items) -> dict[str, str]:
    out = {}
    for it in items or []:
        key = (it.get("localeKey") or "").split(".", 1)[-1]
        if key:
            out[key] = it.get("value")
    return out


def parse(url: str, html: str) -> dict | None:
    m = _UNIT.search(html)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    kind = classify_url(url)
    ptype = _BUILDING.get(d.get("buildingType") or "") or (kind[1] if kind else None)
    if not kind or not ptype:
        return None
    listing_type = kind[0]
    loc = d.get("location") or d  # rental pages put the region under `location`
    row = {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": (d.get("name") or d.get("title") or "")[:300] or None,
        "description": clean_text(d.get("description")),
        "scraped_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "posted_at": d.get("createdAt"),
    }
    for field, key in (("province", "province"), ("city", "city"),
                       ("district", "district"), ("subdistrict", "subDistrict")):
        row[field] = ((loc.get(key) or {}).get("title") or None)
    row["city_lat"], row["city_lon"] = _coord((loc.get("city") or {}).get("coordinate"))

    lat, lon = _coord(loc.get("coordinate"))
    d_lat, d_lon = _coord((loc.get("district") or {}).get("coordinate"))
    if lat is None:
        lat, lon = d_lat, d_lon
    row["lat"], row["lon"] = lat, lon
    # Pinhome usually exposes only the district centroid.
    same = d_lat is not None and lat is not None and abs(lat - d_lat) < 1e-6 and abs(lon - d_lon) < 1e-6
    row["geo_precision"] = "district" if same or lat is None else "listing"

    if listing_type == "sale":
        specs = d.get("specs") or {}
        extra = _spec_map(d.get("specsAndFacilities"))
        row.update(
            price=_num(d.get("minPrice")),
            rent_period=None,
            land_area=_num(specs.get("surfaceArea")),
            building_area=_num(specs.get("buildingArea")),
            bedrooms=_num(specs.get("bedroom")),
            bathrooms=_num(specs.get("restroom")),
            floors=_num(specs.get("numberOfFloor")),
            certificate=_tail(specs.get("certificate")),
            furnishing=_tail(extra.get("property_furnished_condition")),
            electricity=_num(extra.get("electricity")),
            on_market=int(bool(d.get("onMarket"))),
        )
    else:
        spec = _spec_map(d.get("specifications"))
        period = _tail(d.get("rentPeriodType") or d.get("rentPeriod")) or "monthly"
        price = _num(d.get("price"))
        months = _PERIOD_MONTHS.get(period)
        row.update(
            price=price * 12 / months if price and months else None,  # rupiah per year
            rent_period=period,
            land_area=_num(spec.get("surface_area")),
            building_area=_num(spec.get("building_area")),
            bedrooms=_num(spec.get("total_bedroom")),
            bathrooms=_num(spec.get("total_toilet")),
            floors=_num(spec.get("total_floor")),
            certificate=None,
            furnishing=_tail(spec.get("property_furnished_condition")),
            electricity=_num(spec.get("electricity")),
            on_market=int("active" in (d.get("status") or "")),
        )
    if not row["price"]:
        return None
    return row
