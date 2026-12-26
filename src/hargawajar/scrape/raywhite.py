"""Ray White Indonesia adapter: .xml.gz sitemap -> page /properti/<id>/<slug> -> JSON-LD + specification table.

Findings (Dec 2026):
- robots.txt only disallows /api, /eflyer, /listing/suburb, etc.; /properti/... is allowed.
- JSON-LD `Product` (price) + `Place` (city, province; `geo` is usually null). "Specification" table:
  Building Size, Land Size, Certificate, Bedroom, Bathroom, Carport. The rent period is in the price text
  ("IDR 50000000 Yearly"). The category is in the section heading ("Rumah for Sale in ..."); shophouses
  fall under "Komersial"/"Kantor", so they are accepted only when the listing title mentions one. There is no structured district; coordinates are almost never present.
- The sitemap also contains agent pages: ignored, and the seller name in JSON-LD is not read.
"""
from __future__ import annotations

import re

from .base import Fetcher, clean_text
from .brighton import guess_from_slug
from .extra_common import (
    IndexPage, IndexResult, has_type, ld_json, now_iso, num, per_year, period_from_text,
    sitemap_entries, strip_query, text, valid_coord, walk_index,
)

SOURCE = "raywhite"
HOST = "www.raywhite.co.id"
CRAWL_DELAY = 3.0
SITEMAP_INDEX = "https://www.raywhite.co.id/sitemap.xml"
_DETAIL = re.compile(r"^https://www\.raywhite\.co\.id/properti/(\d+)/([^/?#]+)$")
_HEAD = re.compile(r">\s*([A-Za-z][A-Za-z ]{2,30}?)\s+for\s+(Sale|Rent)\s+in\b", re.I)
_RUKO_TITLE = re.compile(r"\bruko\b|\brukan\b|shop\s*house", re.I)
_TYPE = {"rumah": "house", "ruko": "shophouse", "tanah": "land", "apartemen": "apartment", "apartment": "apartment"}
_SPEC = re.compile(r"(Building Size|Land Size|Certificate|Bedroom|Bathroom|Carport|Floor|Electricity)\s*\|?\s*:\s*([^|]*)")
_PERIOD = re.compile(r"IDR\s*[\d.,]+\s*(Yearly|Monthly|Weekly|Daily)", re.I)
_TAG = re.compile(r"<[^>]+>")


def classify_url(url: str) -> tuple[str, str] | None:
    """Guess from the slug (see brighton.guess_from_slug); `parse` sets the actual type."""
    m = _DETAIL.match(strip_query(url))
    return guess_from_slug(m.group(2)) if m else None


def seed_index_urls() -> list[IndexPage]:
    return [IndexPage(SITEMAP_INDEX)]


def parse_index(page: IndexPage, content: bytes) -> IndexResult:
    res = IndexResult()
    for loc, lastmod in sitemap_entries(content):
        if loc.endswith((".xml", ".xml.gz")):
            res.more.append(IndexPage(loc))
        elif _DETAIL.match(loc):
            res.listings.append((loc, lastmod))
    return res


def iter_sitemap_urls(fetcher: Fetcher):
    yield from walk_index(fetcher, seed_index_urls(), parse_index, classify_url)


def parse(url: str, html: str) -> dict | None:
    url = strip_query(url)
    head = _HEAD.search(html)
    if not head:
        return None
    listing_type = "sale" if head.group(2).lower() == "sale" else "rent"
    nodes = ld_json(html)
    product = next((n for n in nodes if has_type(n, "Product")), None)
    place = next((n for n in nodes if has_type(n, "Place")), {})
    if not product:
        return None
    ptype = _TYPE.get(head.group(1).strip().lower())
    if not ptype and _RUKO_TITLE.search(str(product.get("name") or "")):
        ptype = "shophouse"          # this portal files shophouses under "Komersial"/"Kantor"
    if not ptype:
        return None
    price = num((product.get("offers") or {}).get("price"))
    period = None
    if listing_type == "rent":
        m = _PERIOD.search(_TAG.sub(" ", html))
        period = period_from_text(m.group(1)) if m else None
        price = per_year(price, period)
    if not price:
        return None

    i = html.find("Specification</h3>")
    spec_text = re.sub(r"\s+", " ", _TAG.sub("|", html[i:i + 6000])) if i >= 0 else ""
    spec_text = re.sub(r"(\|\s*)+", "|", spec_text)
    spec = {k.lower(): v.strip() for k, v in _SPEC.findall(spec_text)}
    addr = place.get("address") or {}
    locality = [p.strip() for p in str(addr.get("addressLocality") or "").split(",") if p.strip()]
    geo = place.get("geo") or {}
    lat, lon = valid_coord(geo.get("latitude"), geo.get("longitude"))
    cert = text(spec.get("certificate"))

    return {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": text(product.get("name")),
        "price": price,
        "rent_period": period,
        "land_area": num(spec.get("land size")),
        "building_area": num(spec.get("building size")),
        "bedrooms": num(spec.get("bedroom")),
        "bathrooms": num(spec.get("bathroom")),
        "floors": num(spec.get("floor")),
        "certificate": cert,
        "furnishing": None,
        "electricity": num(spec.get("electricity")),
        "province": text(addr.get("addressRegion")),
        "city": locality[-1] if locality else None,
        "district": locality[0] if len(locality) > 1 else None,
        "subdistrict": None,
        "lat": lat,
        "lon": lon,
        "geo_precision": "listing" if lat is not None else None,
        "city_lat": None,
        "city_lon": None,
        "posted_at": None,
        "on_market": int("InStock" in str((product.get("offers") or {}).get("availability") or "")),
        "description": clean_text(product.get("description")),
        "scraped_at": now_iso(),
        "extra": {k: v for k, v in {
            "source_id": text(product.get("sku")),
            "carports": num(spec.get("carport")),
            "address": clean_text(addr.get("streetAddress"), 300),
        }.items() if v is not None},
    }
