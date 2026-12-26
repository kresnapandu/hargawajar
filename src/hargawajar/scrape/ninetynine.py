"""99.co Indonesia adapter: official LDP sitemap -> detail page -> `__NEXT_DATA__` JSON.

Findings (Dec 2026):
- robots.txt allows /id/properti/...; /api, /id/cari/ and URLs with parameters are disallowed.
- Sitemaps `sitemap-ldp-jual` (141 files) and `sitemap-ldp-sewa` (35 files) at 10,000 URLs each, mixed types.
- Many listings are Rumah123 cross-posts (`flags.r123_cross_post_origin_id`); the ID is kept in
  `extra` so they can be deduplicated.
- `location_pin` comes without the area centroid, so the adapter cannot tell a real pin from one
  dropped on the district/area centroid. `geo_precision`: 'district' when the listing has no
  address (certainly a centroid), otherwise 'unverified'; `listings_extra_crawl.py --fix-geo`
  then sets 'district'/'city'/'shared_point'/'listing' using centroids known from
  Rumah123 (same group, same points).
The `agent`/`developer` blocks are never read.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from .base import Fetcher, clean_text
from .extra_common import (
    IndexPage, IndexResult, now_iso, num, per_year, period_from_text, sitemap_entries, strip_query,
    text, valid_coord, walk_index,
)

SOURCE = "99co"
HOST = "www.99.co"
CRAWL_DELAY = 3.0
SITEMAP_INDEXES = [
    "https://www.99.co/id/sitemap-v1/sitemap-ldp-jual.xml",
    "https://www.99.co/id/sitemap-v1/sitemap-ldp-sewa.xml",
]
_DETAIL = re.compile(r"^https://www\.99\.co/id/properti/([a-z-]+?)-(dijual|disewa)-[^/?#]*$")
_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_TYPE = {"rumah": "house", "apartemen": "apartment", "apartment": "apartment", "ruko": "shophouse", "tanah": "land"}


def classify_url(url: str) -> tuple[str, str] | None:
    m = _DETAIL.match(strip_query(url))
    if not m or m.group(1) not in _TYPE:
        return None
    return ("sale" if m.group(2) == "dijual" else "rent", _TYPE[m.group(1)])


def seed_index_urls() -> list[IndexPage]:
    return [IndexPage(u) for u in SITEMAP_INDEXES]


def parse_index(page: IndexPage, content: bytes) -> IndexResult:
    res = IndexResult()
    for loc, lastmod in sitemap_entries(content):
        if "/sitemap-" in loc and loc.endswith(".xml"):
            res.more.append(IndexPage(loc))
        elif "/id/properti/" in loc:
            res.listings.append((loc, lastmod if lastmod and lastmod[:1].isdigit() else None))
    return res


def iter_sitemap_urls(fetcher: Fetcher):
    yield from walk_index(fetcher, seed_index_urls(), parse_index, classify_url)


def _v(obj) -> str | None:
    return text(obj.get("value")) if isinstance(obj, dict) else None


def _name(obj) -> str | None:
    return text(obj.get("name")) if isinstance(obj, dict) else None


def _epoch(ts) -> str | None:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds") if ts else None
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def parse(url: str, html: str) -> dict | None:
    url = strip_query(url)
    m = _NEXT.search(html)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))["props"]["pageProps"]["data"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return None
    if not isinstance(d, dict) or "attributes" not in d:
        return None
    a = d.get("attributes") or {}
    kind = classify_url(url)
    ptype = _TYPE.get((_v(a.get("property_type")) or "").lower()) or (kind[1] if kind else None)
    if not ptype:
        return None
    price_type = (_v(a.get("price_type")) or "").lower()
    listing_type = (price_type if price_type in ("sale", "rent") else None) or (kind[0] if kind else None)
    if not listing_type:
        return None

    price_obj = d.get("price") or {}
    price = num(price_obj.get("price"))            # already the total price, even when land is listed per m2
    period = None
    if listing_type == "rent":
        period = period_from_text(price_obj.get("unit")) or period_from_text(_v(d.get("rent_type")))
        price = per_year(price, period)
    if not price:
        return None

    loc = d.get("location") or {}
    pin = d.get("location_pin") or {}
    lat, lon = valid_coord(pin.get("lat"), pin.get("long"))
    address = clean_text(" ".join(x for x in (loc.get("street_name"), loc.get("address_1")) if x), 300)
    if lat is None:
        precision = None
    elif not address:
        precision = "district"      # without an address, pin = area centroid (on Rumah123: 0 of 120 were real)
    else:
        precision = "unverified"    # may be a real pin or a centroid; `--fix-geo` decides
    district = _name(loc.get("district"))
    area_level = None
    if not district and _name(loc.get("venue_group")):
        district, area_level = _name(loc.get("venue_group")), "venue_group"
    flags = d.get("flags") or {}
    year = num(a.get("year_built"))
    floors = num(a.get("floors"))
    extra = {k: v for k, v in {
        "source_id": text(d.get("business_id")),
        "r123_id": text(flags.get("r123_cross_post_origin_id")) if flags.get("is_r123_cross_post") else None,
        "moved_coordinate": int(bool(flags.get("is_moved_coordinate"))) if "is_moved_coordinate" in flags else None,
        "year_built": year if year and 1900 <= year <= 2035 else None,
        "facing": _v(a.get("building_orientation")),
        "carports": num(a.get("carports")),
        "garages": num(a.get("garages")),
        "condition": _v(a.get("property_condition")),
        "land_price_type": _v(a.get("land_price_type")),
        "market_type": _v(a.get("market_type")),
        "cluster_name": text(loc.get("cluster_name")),
        "building_name": text(loc.get("building_name")),
        "address": address,
        "area_level": area_level,
        "floor_level": num(loc.get("floor_level")),
        "market_price": num(price_obj.get("market_price")) if listing_type == "sale" else None,
    }.items() if v not in (None, "")}

    return {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": text(d.get("title")),
        "price": price,
        "rent_period": period,
        "land_area": num(_v(a.get("land_area"))),
        "building_area": num(_v(a.get("builtup_area"))),
        "bedrooms": num(a.get("bedrooms")),
        "bathrooms": num(a.get("bathrooms")),
        "floors": floors,
        "certificate": _v(a.get("certificate")),
        "furnishing": _v(a.get("interior")),
        "electricity": num(_v(a.get("electricity"))),
        "province": _name(loc.get("province")),
        "city": _name(loc.get("city")),
        "district": district,       # district; if empty: area name (`extra.area_level`)
        "subdistrict": None,
        "lat": lat,
        "lon": lon,
        "geo_precision": precision,
        "city_lat": None,
        "city_lon": None,
        "posted_at": _epoch((d.get("timestamps") or {}).get("published")),
        "on_market": int((_v(d.get("status")) or "").lower() == "active"),
        "description": clean_text(d.get("description")),
        "scraped_at": now_iso(),
        "extra": extra,
    }
