"""Rumah123 adapter: search results page (SRP) -> detail page -> `property` object in the Next payload.

Findings (Dec 2026):
- robots.txt allows /properti/... and SRPs /jual|sewa/<city>/<type>/?page=N; /api and URLs with
  filter parameters (price-unit-type, sort, etc.) are disallowed -> the query is always stripped from detail URLs.
- The advertised `sitemap-ldp-jual/sewa` sitemaps contain only apartments (the numbered files repeat
  the same content), so house/shophouse/land discovery uses per-city SRPs from `sitemap-srp-*`.
- `locationPin` is sometimes the listing's real point, sometimes exactly the portal's district/city centroid;
  `geo_precision` is downgraded to 'district'/'city' when it equals that centroid.
Only property attributes are stored; the `agent` block is never read.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from .base import Fetcher, clean_text
from .extra_common import (
    IndexPage, IndexResult, flight_text, has_type, json_after, ld_json, now_iso, num, per_year,
    period_from_text, same_point, sitemap_entries, strip_query, text, valid_coord, walk_index,
)

SOURCE = "rumah123"
HOST = "www.rumah123.com"
CRAWL_DELAY = 5.0
BASE = f"https://{HOST}"
LDP_SITEMAPS = [f"{BASE}/sitemap-v3/sitemap-ldp-jual.xml", f"{BASE}/sitemap-v3/sitemap-ldp-sewa.xml"]
SRP_PAGE_SIZE = 20
MAX_SRP_PAGES = 8          # per city per type; enough for a sample, polite to the site

_CODE = {
    "hos": ("sale", "house"), "hor": ("rent", "house"),
    "aps": ("sale", "apartment"), "apr": ("rent", "apartment"),
    "shs": ("sale", "shophouse"), "shr": ("rent", "shophouse"),
    "las": ("sale", "land"), "lar": ("rent", "land"),
}
_DETAIL = re.compile(r"^https://www\.rumah123\.com/properti/(?:[^/?#]+/)*?[^/?#]*?([a-z]{3})(\d+)/?$")
_HREF = re.compile(r'href="(/properti/[^"]+)"')
_PAGE_LINK = re.compile(r"\?page=(\d+)")
_TOTAL = re.compile(r"([\d.]{1,12})\s+properti\b", re.I)
_SRP_CITY = re.compile(r"^https://www\.rumah123\.com/(jual|sewa)/([a-z0-9-]+)/(rumah|apartemen|ruko|tanah)/$")
_TYPE = {"rumah": "house", "apartemen": "apartment", "ruko": "shophouse", "tanah": "land"}
_RENT_TYPE = {0: "daily", 1: "weekly", 2: "monthly", 3: "yearly"}
_MARK = '"pageType":"LDP","property":'


def classify_url(url: str) -> tuple[str, str] | None:
    """(listing_type, property_type) from the ID code at the end of the URL (hos/shs/las/aps; ending in r for rent)."""
    m = _DETAIL.match(strip_query(url))
    return _CODE.get(m.group(1)) if m else None


def seed_index_urls() -> list[IndexPage]:
    pages = []
    for lt, lt_slug in (("sale", "jual"), ("rent", "sewa")):
        for pt_slug, pt in _TYPE.items():
            pages.append(IndexPage(f"{BASE}/{lt_slug}/{pt_slug}/", lt, pt))                     # national SRP
            pages.append(IndexPage(f"{BASE}/sitemap-v3/sitemap-srp-{lt_slug}/sitemap-srp-{lt_slug}-{pt_slug}.xml", lt, pt))
    return pages


def parse_index(page: IndexPage, content: bytes) -> IndexResult:
    res = IndexResult()
    if page.url.endswith(".xml"):
        for loc, _ in sitemap_entries(content):
            m = _SRP_CITY.match(loc)
            if m:                                   # city-level SRPs only
                res.more.append(IndexPage(loc, "sale" if m.group(1) == "jual" else "rent", _TYPE[m.group(3)]))
        return res
    html = content.decode("utf-8", "ignore")
    seen = set()
    for href in _HREF.findall(html):
        url = strip_query(BASE + href.replace("&amp;", "&"))
        if url not in seen and classify_url(url):
            seen.add(url)
            res.listings.append((url, None))
    m = _TOTAL.search(html)
    if m:
        try:
            res.total = int(m.group(1).replace(".", ""))
        except ValueError:
            pass
    if page.page == 1 and res.listings:
        last = max((int(p) for p in _PAGE_LINK.findall(html)), default=1)
        if res.total:
            last = min(last, math.ceil(res.total / SRP_PAGE_SIZE)) if last > 1 else 1
        base = strip_query(page.url)
        for p in range(2, min(last, MAX_SRP_PAGES) + 1):
            res.more.append(IndexPage(f"{base}?page={p}", page.listing_type, page.property_type, p))
    return res


def _ldp_parse_index(page: IndexPage, content: bytes) -> IndexResult:
    res = IndexResult()
    for loc, lastmod in sitemap_entries(content):
        if "/sitemap-" in loc and loc.endswith(".xml"):
            res.more.append(IndexPage(loc))
        else:
            res.listings.append((loc, lastmod))
    return res


def iter_sitemap_urls(fetcher: Fetcher, include_srp: bool = True):
    """Listing URLs from the official LDP sitemaps (practically apartments only), then per-city SRPs."""
    yield from walk_index(fetcher, [IndexPage(u) for u in LDP_SITEMAPS], _ldp_parse_index, classify_url)
    if include_srp:
        yield from walk_index(fetcher, seed_index_urls(), parse_index, classify_url)


def _val(attr) -> str | None:
    """Attribute value {'value':..,'formattedValue':..} -> str."""
    if not isinstance(attr, dict):
        return None
    v = attr.get("value")
    if v in (None, ""):
        v = attr.get("formattedValue")
    return text(v)


def _fmt(attr) -> str | None:
    return text(attr.get("formattedValue")) if isinstance(attr, dict) else None


def _yes(attr) -> int | None:
    v = _fmt(attr)
    return None if v is None else int(v.lower() == "ya")


def _epoch(ts) -> str | None:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds") if ts else None
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _from_jsonld(url: str, html: str, kind: tuple[str, str]) -> dict | None:
    """Fallback when the `property` payload is missing: JSON-LD RealEstateListing (fewer fields)."""
    for node in ld_json(html):
        if not has_type(node, "RealEstateListing"):
            continue
        ent = node.get("mainEntity") or {}
        offer = ent.get("offers") or {}
        price = num(offer.get("price"))
        if not price or kind[0] != "sale":          # JSON-LD has no rent period
            return None
        addr = ent.get("address") or {}
        locality = [p.strip() for p in (addr.get("addressLocality") or "").split(",")]
        lat, lon = valid_coord((ent.get("geo") or {}).get("latitude"), (ent.get("geo") or {}).get("longitude"))
        return {
            "url": url, "source": SOURCE, "listing_type": kind[0], "property_type": kind[1],
            "title": text(ent.get("name") or node.get("name")), "price": price, "rent_period": None,
            "land_area": None, "building_area": num((ent.get("floorSize") or {}).get("value")),
            "bedrooms": num(ent.get("numberOfBedrooms")), "bathrooms": num(ent.get("numberOfBathroomsTotal")),
            "floors": None, "certificate": None, "furnishing": None, "electricity": None,
            "province": text(addr.get("addressRegion")), "city": locality[-1] if locality and locality[-1] else None,
            "district": locality[0] if len(locality) > 1 else None, "subdistrict": None,
            "lat": lat, "lon": lon, "geo_precision": "unknown" if lat is not None else None,
            "city_lat": None, "city_lon": None, "posted_at": text(node.get("datePosted")),
            "on_market": 1, "description": clean_text(ent.get("description")), "scraped_at": now_iso(),
            "extra": {"parsed_from": "jsonld"},
        }
    return None


def parse(url: str, html: str) -> dict | None:
    url = strip_query(url)
    kind = classify_url(url)
    if not kind:
        return None
    p = json_after(flight_text(html), _MARK)
    if not isinstance(p, dict):
        return _from_jsonld(url, html, kind)
    a = p.get("attributes") or {}
    ptype = _TYPE.get((_fmt(p.get("propertyType")) or "").lower(), None) or kind[1]
    if ptype not in _TYPE.values():
        return None
    listing_type = "rent" if str((p.get("priceType") or {}).get("value")) == "1" else kind[0]

    loc = p.get("location") or {}
    prov, city, dist = (loc.get(k) or {} for k in ("province", "city", "district"))
    c_lat, c_lon = valid_coord(city.get("latitude"), city.get("longitude"))
    d_lat, d_lon = valid_coord(dist.get("latitude"), dist.get("longitude"))
    pin = p.get("locationPin") or {}
    lat, lon = valid_coord(pin.get("latitude"), pin.get("longitude"))
    if lat is None:
        if d_lat is not None:
            lat, lon, precision = d_lat, d_lon, "district"
        elif c_lat is not None:
            lat, lon, precision = c_lat, c_lon, "city"
        else:
            precision = None
    elif same_point(lat, lon, d_lat, d_lon):
        precision = "district"
    elif same_point(lat, lon, c_lat, c_lon):
        precision = "city"
    else:
        precision = "listing"

    price_obj = p.get("price") or {}
    offer = num(price_obj.get("offer")) or num(price_obj.get("minValue"))
    display = price_obj.get("display") or ""
    land = num(_val(a.get("landSize")))
    extra: dict = {}
    if re.search(r"/\s*m", display) and "total" not in display.lower():
        extra["price_unit"] = "per_m2"              # display only; `offer` is still the total price
    period = None
    if listing_type == "rent":
        rents = p.get("rentPrices") or []
        rent_display = ((rents[0].get("price") or {}).get("display") if rents else None) or display
        period = period_from_text(rent_display.split("/")[-1] if "/" in rent_display else None)
        if not period:
            period = _RENT_TYPE.get(p.get("rentType"))
        offer = per_year(offer, period)
    if not offer:
        return None

    floors = num(_val(a.get("floors")))
    year = num(_fmt(a.get("buildingYear")))
    extra.update({k: v for k, v in {
        "source_id": (p.get("originId") or {}).get("value"),
        "year_built": year if year and 1900 <= year <= 2035 else None,
        "road_width": _fmt(a.get("roadWidth")),
        "land_width": num(_fmt(a.get("landWidth"))),
        "land_length": num(_fmt(a.get("landLength"))),
        "building_width": num(_fmt(a.get("buildingWidth"))),
        "building_length": num(_fmt(a.get("buildingLength"))),
        "facing": _fmt(a.get("facing")) or _fmt(a.get("buildingOrientation")),
        "is_corner_lot": _yes(a.get("isHook")),
        "carports": num(_val(a.get("carports"))),
        "garages": num(_val(a.get("garages"))),
        "condition": _fmt(a.get("conditions")),
        "imb": _fmt(a.get("imb")),
        "property_location": _fmt(a.get("propertyLocation")),
        "building_name": _fmt(a.get("buildingName")),
        "address": clean_text(p.get("fullAddress"), 300),
        "district_lat": d_lat, "district_lon": d_lon,
        "hide_marker": int(bool(pin.get("hideMarker"))) if pin else None,
        "floor_level": floors if ptype == "apartment" else None,
    }.items() if v not in (None, "")})

    return {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": text(p.get("title")),
        "price": offer,
        "rent_period": period,
        "land_area": land,
        "building_area": num(_val(a.get("buildingSize"))),
        "bedrooms": num(_val(a.get("bedrooms"))),
        "bathrooms": num(_val(a.get("bathrooms"))),
        "floors": None if ptype == "apartment" else floors,     # apartments: this number is the unit's floor level
        "certificate": _fmt(a.get("certification")),
        "furnishing": _fmt(a.get("furnishing")),
        "electricity": num(_val(a.get("electricity"))),
        "province": text(prov.get("name")),
        "city": text(city.get("name")),
        "district": text(dist.get("name")),
        "subdistrict": None,
        "lat": lat,
        "lon": lon,
        "geo_precision": precision,
        "city_lat": c_lat,
        "city_lon": c_lon,
        "posted_at": _epoch((p.get("time") or {}).get("posted")),
        "on_market": int((p.get("instanceInfo") or {}).get("status") == 1
                         and not (p.get("instanceInfo") or {}).get("isRemoved")),
        "description": clean_text(p.get("description")),
        "scraped_at": now_iso(),
        "extra": extra,
    }
