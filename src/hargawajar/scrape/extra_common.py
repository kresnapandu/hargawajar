"""Shared helpers for the additional portal adapters (rumah123, 99.co, dotproperty, brighton, raywhite).

Same conventions as pinhome.py: rows use the `db.LISTING_COLS` column names, rent is normalised to
rupiah per year, descriptions go through `clean_text`, and agent/owner personal data is never collected.
Fields outside LISTING_COLS (year built, road width, etc.) go into `row["extra"]` (dict).

URL discovery interface used by `scripts/lake/listings_extra_crawl.py`:
    seed_index_urls() -> list[IndexPage]
    parse_index(page, content: bytes) -> IndexResult
Each adapter's `iter_sitemap_urls(fetcher)` is built from those two functions via `walk_index`.
"""
from __future__ import annotations

import gzip
import html as _html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

PROPERTY_TYPES = ("house", "apartment", "shophouse", "land")
PERIOD_MONTHS = {"daily": 1 / 30, "weekly": 7 / 30, "monthly": 1, "yearly": 12}

_LOC_BLOCK = re.compile(r"<url>(.*?)</url>", re.S)
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_LASTMOD = re.compile(r"<lastmod>\s*([^<\s]+)\s*</lastmod>")
_LDJSON = re.compile(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
_FLIGHT = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
_PERIOD_WORDS = (
    ("yearly", re.compile(r"tahun|thn|\bth\b|year|annual", re.I)),
    ("monthly", re.compile(r"bulan|bln|month", re.I)),
    ("weekly", re.compile(r"minggu|week", re.I)),
    ("daily", re.compile(r"hari|malam|day|night", re.I)),
)


@dataclass(frozen=True)
class IndexPage:
    """Discovery page (sitemap or search results page)."""
    url: str
    listing_type: str | None = None    # None = mixed (sitemap)
    property_type: str | None = None
    page: int = 1


@dataclass
class IndexResult:
    listings: list[tuple[str, str | None]] = field(default_factory=list)   # (url, lastmod)
    more: list[IndexPage] = field(default_factory=list)                    # further index pages
    total: int | None = None                                               # listing count claimed by the page


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def strip_query(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path, "", ""))


def num(value) -> float | None:
    """Positive number or None (handles '1.300', '60 m2', 0, '')."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(value).replace(" ", " "))
    if not m:
        return None
    try:
        v = float(m.group(0).replace(",", "."))
    except ValueError:
        return None
    return v if v > 0 else None


def text(value, limit: int = 300) -> str | None:
    if value is None:
        return None
    s = _html.unescape(str(value)).strip()
    return s[:limit] if s and s not in ("-", "$undefined") else None


def period_from_text(s: str | None) -> str | None:
    """'/tahun', 'Yearly', 'per bulan' -> yearly/monthly/weekly/daily."""
    if not s:
        return None
    for name, rx in _PERIOD_WORDS:
        if rx.search(s):
            return name
    return None


def per_year(price: float | None, period: str | None) -> float | None:
    months = PERIOD_MONTHS.get(period or "")
    return price * 12 / months if price and months else None


def valid_coord(lat, lon) -> tuple[float, float] | tuple[None, None]:
    """Only coordinates inside Indonesia's bounding box; (0,0) and junk are dropped."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, None
    if -11.5 <= lat <= 6.5 and 94.5 <= lon <= 141.5 and (abs(lat) > 1e-9 or abs(lon) > 1e-9):
        return lat, lon
    return None, None


def same_point(lat, lon, lat2, lon2, tol: float = 2e-4) -> bool:
    if None in (lat, lon, lat2, lon2):
        return False
    return abs(lat - lat2) < tol and abs(lon - lon2) < tol


def ld_json(html: str) -> list:
    """All JSON-LD objects on the page, with `@graph` flattened."""
    out = []
    for m in _LDJSON.finditer(html):
        try:
            d = json.loads(m.group(1), strict=False)
        except json.JSONDecodeError:
            continue
        for item in (d if isinstance(d, list) else [d]):
            if isinstance(item, dict) and isinstance(item.get("@graph"), list):
                out.extend(g for g in item["@graph"] if isinstance(g, dict))
            elif isinstance(item, dict):
                out.append(item)
    return out


def has_type(node: dict, name: str) -> bool:
    t = node.get("@type")
    return name in t if isinstance(t, list) else t == name


def flight_text(html: str) -> str:
    """Concatenated React Server Components payload (`self.__next_f.push`)."""
    parts = []
    for m in _FLIGHT.finditer(html):
        try:
            parts.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    return "".join(parts)


def json_after(s: str, marker: str):
    """The JSON object following `marker` in the text, or None."""
    i = s.find(marker)
    if i < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(s, i + len(marker))
    except json.JSONDecodeError:
        return None
    return obj


def sitemap_entries(content: bytes) -> list[tuple[str, str | None]]:
    """[(loc, lastmod)] from a sitemap/sitemap index; accepts gzip."""
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    t = content.decode("utf-8", "ignore")
    out = []
    blocks = _LOC_BLOCK.findall(t)
    if blocks:
        for b in blocks:
            m = _LOC.search(b)
            if m:
                lm = _LASTMOD.search(b)
                out.append((_html.unescape(m.group(1)), lm.group(1) if lm else None))
    else:
        out = [(_html.unescape(u), None) for u in _LOC.findall(t)]
    return out


def walk_index(fetcher, seeds, parse_index, classify_url):
    """Walk all index pages; yield listing URLs that pass `classify_url`."""
    queue, seen = list(seeds), set()
    while queue:
        page = queue.pop(0)
        if page.url in seen:
            continue
        seen.add(page.url)
        r = fetcher.get(page.url)
        if r is None:
            continue
        res = parse_index(page, r.content)
        queue.extend(res.more)
        for url, _ in res.listings:
            if classify_url(url):
                yield url
