"""Brighton Real Estate adapter: sitemap `sitemap_cariproperti*.xml` -> detail page -> JSON-LD.

Findings (Dec 2026):
- robots.txt disallows every URL with a query (`Disallow: /*?`), /api/ and RSS; detail pages
  /cari-properti/view/<slug> are allowed. Never requests a URL containing `?`.
- JSON-LD `RealEstateListing` + `Accommodation` + `Offer`: price, sale/rent (businessFunction),
  land/building area, rooms, electricity, certificate, furnishing, district/city/province.
- NO listing coordinates (lat/lon always None; location only goes down to area/district name).
- The rent period is not structured: taken from the description text when present, otherwise assumed
  yearly and flagged with `extra.rent_period_assumed`.
The `Person` node (agent) is ignored.
"""
from __future__ import annotations

import re

from .base import Fetcher, clean_text
from .extra_common import (
    IndexPage, IndexResult, has_type, ld_json, now_iso, num, per_year, period_from_text,
    sitemap_entries, strip_query, text, walk_index,
)

SOURCE = "brighton"
HOST = "www.brighton.co.id"
CRAWL_DELAY = 3.0
SITEMAP_INDEX = "https://www.brighton.co.id/sitemap.xml"
_DETAIL = re.compile(r"^https://www\.brighton\.co\.id/cari-properti/view/([^/?#]+)$")
_TYPE = {"rumah": "house", "ruko": "shophouse", "tanah": "land", "apartment": "apartment", "apartemen": "apartment"}
_RENT_WORD = re.compile(r"(?:^|-)(?:di)?sewa(?:kan)?(?:-|$)|(?:^|-)(?:for-)?rent(?:-|$)|(?:^|-)dikontrakkan(?:-|$)", re.I)
_SALE_WORD = re.compile(r"(?:^|-)(?:di)?jual(?:-|$)|(?:^|-)for-sale(?:-|$)", re.I)
_SLUG_TYPE = (
    ("shophouse", re.compile(r"(?:^|-)ruko(?:-|$)|shophouse", re.I)),
    ("land", re.compile(r"(?:^|-)(?:tanah|kavling|kapling|lahan)(?:-|$)", re.I)),
    ("apartment", re.compile(r"(?:^|-)(?:apartemen|apartment|apart|apt)(?:-|$)", re.I)),
    ("house", re.compile(r"(?:^|-)(?:rumah|house|hunian)(?:-|$)", re.I)),
)
_RENT_DESC = re.compile(r"(?:/|per)\s*(tahun|thn|th|bulan|bln)\b", re.I)


def guess_from_slug(slug: str) -> tuple[str, str]:
    """Guess (listing_type, property_type) from the title slug; default ('sale', 'house')."""
    lt = "rent" if _RENT_WORD.search(slug) and not _SALE_WORD.search(slug) else "sale"
    for name, rx in _SLUG_TYPE:
        if rx.search(slug):
            return lt, name
    return lt, "house"


def classify_url(url: str) -> tuple[str, str] | None:
    """Brighton detail URLs carry no type: the result is a GUESS from the slug (used for stratification).
    `parse` sets the actual type from JSON-LD."""
    m = _DETAIL.match(strip_query(url))
    return guess_from_slug(m.group(1)) if m and "?" not in url else None


def seed_index_urls() -> list[IndexPage]:
    return [IndexPage(SITEMAP_INDEX)]


def parse_index(page: IndexPage, content: bytes) -> IndexResult:
    res = IndexResult()
    for loc, lastmod in sitemap_entries(content):
        if loc.endswith(".xml"):
            if "sitemap_cariproperti" in loc:
                res.more.append(IndexPage(loc))
        elif _DETAIL.match(loc):
            res.listings.append((loc, lastmod))
    return res


def iter_sitemap_urls(fetcher: Fetcher):
    yield from walk_index(fetcher, seed_index_urls(), parse_index, classify_url)


def parse(url: str, html: str) -> dict | None:
    url = strip_query(url)
    nodes = ld_json(html)
    listing = next((n for n in nodes if has_type(n, "RealEstateListing")), None)
    offer = next((n for n in nodes if has_type(n, "Offer")), None)
    prop = next((n for n in nodes if isinstance(n.get("additionalProperty"), list)), None)
    if not listing or not offer or not prop:
        return None
    props = {str(p.get("name", "")).strip().lower(): p.get("value") for p in prop["additionalProperty"]
             if isinstance(p, dict)}
    ptype = _TYPE.get(str(props.get("tipe properti", "")).strip().lower())
    if not ptype:
        return None
    func = str(offer.get("businessFunction") or "")
    listing_type = "rent" if func.endswith("LeaseOut") else "sale" if func.endswith("Sell") else None
    if not listing_type:
        return None
    price = num(offer.get("price"))
    description = listing.get("description")
    period, extra = None, {}
    if listing_type == "rent":
        m = _RENT_DESC.search(description or "")
        period = period_from_text(m.group(1)) if m else None
        if not period:
            period, extra["rent_period_assumed"] = "yearly", 1
        price = per_year(price, period)
    if not price:
        return None

    addr = prop.get("address") or {}
    locality = [p.strip() for p in str(addr.get("addressLocality") or "").split(",") if p.strip()]
    known = {"tipe properti", "luas tanah", "listrik", "sertifikat", "furnish"}
    for k, v in props.items():
        if k not in known and v not in (None, "", "-"):
            extra[k.replace(" ", "_")] = v
    street = clean_text(addr.get("streetAddress"), 300)
    if street:
        extra["address"] = street
    if listing.get("identifier"):
        extra["source_id"] = text(listing.get("identifier"))

    return {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": text(listing.get("name")),
        "price": price,
        "rent_period": period,
        "land_area": num(props.get("luas tanah")),
        "building_area": num((prop.get("floorSize") or {}).get("value")),
        "bedrooms": num(prop.get("numberOfBedrooms") or prop.get("numberOfRooms")),
        "bathrooms": num(prop.get("numberOfBathroomsTotal")),
        "floors": num(props.get("jumlah lantai") or props.get("lantai")),
        "certificate": text(props.get("sertifikat")),
        "furnishing": text(props.get("furnish")),
        "electricity": num(props.get("listrik")),
        "province": text(addr.get("addressRegion")),
        "city": locality[-1] if locality else None,
        "district": locality[0] if len(locality) > 1 else None,
        "subdistrict": None,
        "lat": None,
        "lon": None,
        "geo_precision": None,          # the portal does not expose coordinates
        "city_lat": None,
        "city_lon": None,
        "posted_at": text(listing.get("datePosted")),
        "on_market": int("InStock" in str(offer.get("availability") or "")),
        "description": clean_text(description),
        "scraped_at": now_iso(),
        "extra": extra,
    }
