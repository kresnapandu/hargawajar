"""Dot Property Indonesia adapter: category page (?page=N) -> ad page /ads/...

Findings (Dec 2026):
- No public sitemap (sitemap.xml is 404); robots.txt allows category pages and /ads/.
  Discovery uses the category pages per type (25 ads per page).
- Ad pages contain JSON-LD Product (price), GeoCoordinates microdata (lat/lon per ad),
  a category > province > city > area breadcrumb, and a feature list (rooms, land/building area, floors).
- The /shophouse-for-* categories hold all commercial properties (breadcrumb "commercial-property-for-*");
  ads there are only accepted as shophouses when the title mentions one (ruko/rukan/shophouse).
- Certificate, electricity and furnishing are not structured (only in the description text).
Advertiser/agent names are not collected.
"""
from __future__ import annotations

import html as _html
import math
import re

from .base import Fetcher, clean_text
from .extra_common import (
    IndexPage, IndexResult, has_type, ld_json, now_iso, num, per_year, period_from_text, strip_query,
    text, valid_coord, walk_index,
)

SOURCE = "dotproperty"
HOST = "www.dotproperty.id"
CRAWL_DELAY = 3.0
BASE = f"https://{HOST}"
PAGE_SIZE = 25
MAX_PAGES = 60          # per category

# category -> (listing_type, property_type)
CATEGORIES = {
    "houses-for-sale": ("sale", "house"),
    "townhouses-for-sale": ("sale", "house"),
    "land-for-sale": ("sale", "land"),
    "shophouse-for-sale": ("sale", "shophouse"),
    "condos-for-sale": ("sale", "apartment"),
    "houses-for-rent": ("rent", "house"),
    "townhouses-for-rent": ("rent", "house"),
    "land-for-rent": ("rent", "land"),
    "shophouse-for-rent": ("rent", "shophouse"),
    "condos-for-rent": ("rent", "apartment"),
    "apartments-for-rent": ("rent", "apartment"),
}
_COMMERCIAL = {"commercial-property-for-sale": "sale", "commercial-property-for-rent": "rent"}
_RUKO_TITLE = re.compile(r"\bruko\b|\brukan\b|shop\s*house", re.I)
_SLUG = {"rumah": "house", "townhouse": "house", "tanah": "land", "komersial": "shophouse", "ruko": "shophouse",
         "apartemen": "apartment", "kondominium": "apartment", "kondo": "apartment"}
_AD = re.compile(r"^https://www\.dotproperty\.id/ads/([a-z]+)(?:-[a-z]+)*?-(dijual|disewa)-(?!atau-)[^/?#]*$")
_AD_HREF = re.compile(r'href="(https://www\.dotproperty\.id/ads/[^"#?]+)"')
_TOTAL = re.compile(r"([\d.,]+)\s+listing of", re.I)
_CRUMB = re.compile(
    r'itemprop="item"\s+href="https://www\.dotproperty\.id/([a-z-]+-for-(?:sale|rent))(?:/[^"]*)?"[^>]*>\s*'
    r'<span itemprop="name">([^<]*)</span>')
_LAT = re.compile(r'itemprop="latitude"\s+content="([^"]+)"')
_LON = re.compile(r'itemprop="longitude"\s+content="([^"]+)"')
_FEATURE = re.compile(r"<span>\s*([A-Za-z ]{3,30}):\s*([\d.,]+)")
_H1 = re.compile(r'<h1 class="page-title">\s*(.*?)\s*</h1>', re.S)
_PRICE_TITLE = re.compile(r'<div class="price-title">(.*?)</div>', re.S)
_OG_DESC = re.compile(r'<meta property="og:description" content="([^"]*)"')


def classify_url(url: str) -> tuple[str, str] | None:
    """Guess from the ad slug; the page's breadcrumb category decides in `parse`."""
    url = strip_query(url)
    if "-dijual-atau-disewa-" in url:
        return None                       # sale and rent prices are mixed
    m = _AD.match(url)
    if not m or m.group(1) not in _SLUG:
        return None
    return ("sale" if m.group(2) == "dijual" else "rent", _SLUG[m.group(1)])


def seed_index_urls() -> list[IndexPage]:
    return [IndexPage(f"{BASE}/{cat}", lt, pt) for cat, (lt, pt) in CATEGORIES.items()]


def parse_index(page: IndexPage, content: bytes) -> IndexResult:
    html = content.decode("utf-8", "ignore")
    res = IndexResult()
    seen = set()
    for url in _AD_HREF.findall(html):
        if url not in seen and "-dijual-atau-disewa-" not in url:
            seen.add(url)
            res.listings.append((url, None))
    m = _TOTAL.search(html)
    if m:
        try:
            res.total = int(re.sub(r"[.,]", "", m.group(1)))
        except ValueError:
            pass
    if page.page == 1 and res.listings and res.total:
        last = min(math.ceil(res.total / PAGE_SIZE), MAX_PAGES)
        base = strip_query(page.url)
        for p in range(2, last + 1):
            res.more.append(IndexPage(f"{base}?page={p}", page.listing_type, page.property_type, p))
    return res


def iter_sitemap_urls(fetcher: Fetcher):
    """No sitemap: walk the category pages (capped at MAX_PAGES per category)."""
    yield from walk_index(fetcher, seed_index_urls(), parse_index, lambda u: True)


def parse(url: str, html: str) -> dict | None:
    url = strip_query(url)
    crumbs = _CRUMB.findall(html)
    kind = CATEGORIES.get(crumbs[0][0]) if crumbs else None
    h1 = _H1.search(html)
    if not kind and crumbs and crumbs[0][0] in _COMMERCIAL:
        # This portal's "shophouse" category is really all commercial property (boarding houses, warehouses, offices...):
        # only accepted as a shophouse when the ad title mentions it.
        if h1 and _RUKO_TITLE.search(h1.group(1)):
            kind = (_COMMERCIAL[crumbs[0][0]], "shophouse")
    if not kind:
        return None
    listing_type, ptype = kind
    product = next((n for n in ld_json(html) if has_type(n, "Product")), None)
    if not product:
        return None
    offer = product.get("offers") or {}
    price = num(offer.get("price")) or num((offer.get("priceSpecification") or {}).get("price"))
    period = None
    if listing_type == "rent":
        m = _PRICE_TITLE.search(html)
        period = period_from_text(re.sub(r"<[^>]+>", " ", m.group(1)).split("/")[-1]) if m and "/" in m.group(1) else None
        price = per_year(price, period)
    if not price:
        return None

    names = [text(n) for _, n in crumbs[1:]]          # province, city, area
    province, city, area = (names + [None, None, None])[:3]
    lat_m, lon_m = _LAT.search(html), _LON.search(html)
    lat, lon = valid_coord(lat_m.group(1), lon_m.group(1)) if lat_m and lon_m else (None, None)
    feats = {k.strip().lower(): num(v.replace(",", "")) for k, v in _FEATURE.findall(html)}
    desc = _OG_DESC.search(html)

    return {
        "url": url,
        "source": SOURCE,
        "listing_type": listing_type,
        "property_type": ptype,
        "title": text(re.sub(r"\s+", " ", h1.group(1))) if h1 else text(product.get("name")),
        "price": price,
        "rent_period": period,
        "land_area": feats.get("luas tanah"),
        "building_area": feats.get("area yang digunakan"),
        "bedrooms": feats.get("kamar tidur"),
        "bathrooms": feats.get("kamar mandi"),
        "floors": None if ptype == "apartment" else feats.get("lantai"),
        "certificate": None,
        "furnishing": None,
        "electricity": None,
        "province": province,
        "city": city,
        "district": area,          # the portal's "area": may be a district or a village
        "subdistrict": None,
        "lat": lat,
        "lon": lon,
        "geo_precision": "listing" if lat is not None else None,
        "city_lat": None,
        "city_lon": None,
        "posted_at": None,
        "on_market": 1,
        "description": clean_text(_html.unescape(desc.group(1))) if desc else None,
        "scraped_at": now_iso(),
        "extra": {k: v for k, v in {
            "floor_level": feats.get("lantai") if ptype == "apartment" else None,
            "category": crumbs[0][0],
        }.items() if v is not None},
    }
