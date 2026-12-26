"""Fill the frontier from sitemaps and crawl detail pages with stratified sampling."""
from __future__ import annotations

import random
from datetime import datetime, timezone

from .. import db
from . import pinhome
from .base import Blocked, Fetcher

# Share of each segment in one crawl round, so shophouses/land/rentals are not drowned out
# by houses for sale, which are far more numerous.
DEFAULT_MIX = {
    ("sale", "house"): 0.26, ("sale", "apartment"): 0.12, ("sale", "shophouse"): 0.08,
    ("sale", "land"): 0.10, ("rent", "house"): 0.14, ("rent", "apartment"): 0.14,
    ("rent", "shophouse"): 0.12, ("rent", "land"): 0.04,
}


def seed(log=print) -> int:
    fetcher = Fetcher()
    n = 0
    try:
        with db.session() as con:
            batch = []
            for url in pinhome.iter_sitemap_urls(fetcher):
                kind = pinhome.classify_url(url)
                if not kind:
                    continue
                batch.append((url, pinhome.SOURCE, kind[0], kind[1]))
                if len(batch) >= 20000:
                    n += _flush(con, batch)
                    log(f"frontier: {n} URLs")
            n += _flush(con, batch)
    finally:
        fetcher.close()
    return n


def _flush(con, batch) -> int:
    con.executemany(
        "INSERT OR IGNORE INTO frontier(url, source, listing_type, property_type) VALUES (?,?,?,?)",
        batch,
    )
    con.commit()
    k = len(batch)
    batch.clear()
    return k


def _pick(con, limit: int, mix: dict) -> list[str]:
    urls: list[str] = []
    for (lt, pt), share in mix.items():
        want = max(1, round(limit * share))
        rows = con.execute(
            "SELECT url FROM frontier WHERE source=? AND status='pending' AND listing_type=? "
            "AND property_type=? ORDER BY RANDOM() LIMIT ?",
            (pinhome.SOURCE, lt, pt, want),
        ).fetchall()
        urls += [r["url"] for r in rows]
    random.shuffle(urls)
    return urls[:limit]


def crawl(limit: int = 1000, mix: dict | None = None, log=print) -> dict:
    stats = {"done": 0, "gone": 0, "error": 0}
    fetcher = Fetcher()
    con = db.connect()
    try:
        urls = _pick(con, limit, mix or DEFAULT_MIX)
        log(f"crawling {len(urls)} pages")
        for i, url in enumerate(urls, 1):
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            try:
                r = fetcher.get(url)
            except Blocked as e:
                log(f"stopped: {e}")
                break
            except PermissionError:
                status = "gone"
            else:
                if r is None:
                    status = "gone"
                else:
                    row = pinhome.parse(url, r.text)
                    if row:
                        db.upsert_listing(con, row)
                        status = "done"
                    else:
                        status = "error"
            stats[status] += 1
            con.execute(
                "UPDATE frontier SET status=?, tries=tries+1, fetched_at=? WHERE url=?",
                (status, now, url),
            )
            if i % 25 == 0:
                con.commit()
                log(f"{i}/{len(urls)} {stats}")
        con.commit()
    finally:
        con.close()
        fetcher.close()
    return stats
