"""Crawl a stratified sample of the extra listing portals into the `listings_extra` lake SQLite.

Portals: rumah123, 99co, dotproperty, brighton, raywhite (adapters in src/hargawajar/scrape/).
Output: data/lake/listings_extra/listings_extra.sqlite
    listings     columns = hargawajar.db.LISTING_COLS + `extra` (JSON: year built, road width, etc.)
    frontier     detail URLs (random sample from sitemaps / search result pages), status per URL
    index_pages  sitemaps & search pages used for URL discovery
    volume       listing URL count per sitemap per (sale/rent, type) -> population size

Polite: project User-Agent, robots.txt checked twice (Fetcher's parser + the wildcard matcher here),
per-host delay (rumah123 5 s, others 3 s), one connection per host, stops on repeated 403/429.
Can be resumed at any time: rerun the same command.

    .venv\\Scripts\\python.exe scripts\\lake\\listings_extra_crawl.py                 # all portals, target 3000/portal
    .venv\\Scripts\\python.exe scripts\\lake\\listings_extra_crawl.py --portals 99co --target 500
    .venv\\Scripts\\python.exe scripts\\lake\\listings_extra_crawl.py --stats
    .venv\\Scripts\\python.exe scripts\\lake\\listings_extra_crawl.py --fix-geo
To stop cleanly: create the file data/lake/listings_extra/STOP.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from hargawajar import config  # noqa: E402
from hargawajar.db import LISTING_COLS, SCHEMA  # noqa: E402
from hargawajar.scrape import brighton, dotproperty, ninetynine, raywhite, rumah123  # noqa: E402
from hargawajar.scrape.base import Blocked, Fetcher  # noqa: E402
from hargawajar.scrape.extra_common import IndexPage  # noqa: E402

OUT_DIR = ROOT / "data" / "lake" / "listings_extra"
DB_PATH = OUT_DIR / "listings_extra.sqlite"
LOG_PATH = OUT_DIR / "crawl.log"
STOP_FILE = OUT_DIR / "STOP"

ADAPTERS = {m.SOURCE: m for m in (rumah123, ninetynine, dotproperty, brighton, raywhite)}
# Per-host delays are set here (config.py is not changed on disk).
config.HOST_DELAY.update({m.HOST: m.CRAWL_DELAY for m in ADAPTERS.values()})

# Sample share per stratum: shophouses & land for sale are oversampled on purpose.
QUOTA_SHARE = {
    ("sale", "shophouse"): 0.22, ("sale", "land"): 0.22, ("sale", "house"): 0.18, ("sale", "apartment"): 0.08,
    ("rent", "shophouse"): 0.12, ("rent", "house"): 0.10, ("rent", "apartment"): 0.04, ("rent", "land"): 0.04,
}
PER_INDEX_CAP = 150         # max URLs per stratum taken from one sitemap file
FRESH_DAYS = 400            # sitemap URLs with an older lastmod than this are not sampled
MAX_TRIES = 2

EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS index_pages (
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    listing_type TEXT,
    property_type TEXT,
    page INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | done | gone | robots | error
    n_listings INTEGER,
    n_new INTEGER,
    total INTEGER,                            -- listing count claimed by the search page
    rnd REAL,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_index_status ON index_pages(source, status);
CREATE TABLE IF NOT EXISTS volume (
    source TEXT NOT NULL,
    index_url TEXT NOT NULL,
    listing_type TEXT NOT NULL,
    property_type TEXT NOT NULL,
    n INTEGER NOT NULL,
    n_fresh INTEGER NOT NULL,
    PRIMARY KEY (source, index_url, listing_type, property_type)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_log_lock = threading.Lock()


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    with _log_lock:
        print(line, flush=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=120)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(SCHEMA)
    con.executescript(EXTRA_SCHEMA)
    for table, col, decl in (("listings", "extra", "TEXT"), ("frontier", "rnd", "REAL"),
                             ("frontier", "lastmod", "TEXT")):
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            try:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass                            # another thread already added it
    con.execute("CREATE INDEX IF NOT EXISTS ix_frontier_pick ON frontier(source, status, listing_type, property_type, rnd)")
    con.commit()
    return con


# ---------------------------------------------------------------- robots.txt with wildcards
class Robots:
    """Google-style robots.txt matcher (`*`, `$`, longest rule wins) for the group `User-agent: *`.

    `urllib.robotparser`, used by Fetcher, does not understand wildcards, so this is a second layer."""

    def __init__(self, text: str | None):
        self.rules: list[tuple[bool, re.Pattern, int]] = []
        if not text:
            return
        agents, in_rules, star = [], False, False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, value = (p.strip() for p in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                star = "*" in agents
            elif key in ("allow", "disallow"):
                in_rules = True
                if star and value:
                    rx = re.escape(value).replace(r"\*", ".*")
                    if rx.endswith(r"\$"):
                        rx = rx[:-2] + "$"
                    self.rules.append((key == "allow", re.compile(rx), len(value)))
            # sitemap/crawl-delay: does not change the group

    def allowed(self, url: str) -> bool:
        p = urlsplit(url)
        path = p.path + ("?" + p.query if p.query else "")
        best = (-1, True)
        for allow, rx, n in self.rules:
            if rx.match(path) and (n > best[0] or (n == best[0] and allow)):
                best = (n, allow)
        return best[1]


# ---------------------------------------------------------------- per-portal worker
class PortalWorker:
    def __init__(self, mod, target: int, max_requests: int | None):
        self.mod, self.source, self.target = mod, mod.SOURCE, target
        self.max_requests = max_requests
        self.quota = {k: max(1, round(v * target)) for k, v in QUOTA_SHARE.items()}
        self.con = connect()
        self.fetcher = Fetcher(timeout=60.0)
        self.robots: Robots | None = None
        self.requests = 0
        self.rng = random.Random()
        self.cutoff = (datetime.now(timezone.utc) - timedelta(days=FRESH_DAYS)).strftime("%Y-%m-%d")

    # -- web access
    def fetch(self, url: str):
        """Return a 200 response, None (gone), or raise PermissionError/Blocked."""
        if self.robots is None:
            r = self.fetcher.get(f"https://{self.mod.HOST}/robots.txt", check_robots=False)
            self.robots = Robots(r.text if r is not None else None)
        if urlsplit(url).netloc != self.mod.HOST or not self.robots.allowed(url):
            raise PermissionError(url)
        self.requests += 1
        return self.fetcher.get(url)

    # -- URL discovery
    def seed(self) -> None:
        n = self.con.execute("SELECT COUNT(*) FROM index_pages WHERE source=?", (self.source,)).fetchone()[0]
        if n == 0:
            self.add_index(self.mod.seed_index_urls())
            self.con.commit()

    def add_index(self, pages) -> None:
        self.con.executemany(
            "INSERT OR IGNORE INTO index_pages (url, source, listing_type, property_type, page, rnd) VALUES (?,?,?,?,?,?)",
            [(p.url, self.source, p.listing_type, p.property_type, p.page, self.rng.random()) for p in pages])

    def do_index(self, row) -> None:
        url = row["url"]
        try:
            r = self.fetch(url)
        except PermissionError:
            self.con.execute("UPDATE index_pages SET status='robots', fetched_at=? WHERE url=?", (now_iso(), url))
            self.con.commit()
            return
        if r is None:
            self.con.execute("UPDATE index_pages SET status='gone', fetched_at=? WHERE url=?", (now_iso(), url))
            self.con.commit()
            return
        page = IndexPage(url, row["listing_type"], row["property_type"], row["page"])
        res = self.mod.parse_index(page, r.content)
        self.add_index(res.more)
        by_stratum: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
        counts: dict[tuple[str, str], list[int]] = {}
        for u, lastmod in res.listings:
            kind = (page.listing_type, page.property_type) if page.listing_type else self.mod.classify_url(u)
            kind = kind or ("-", "other")
            fresh = not (lastmod and lastmod[:10] < self.cutoff)
            c = counts.setdefault(kind, [0, 0])
            c[0] += 1
            c[1] += fresh
            if fresh and kind in QUOTA_SHARE:
                by_stratum.setdefault(kind, []).append((u, lastmod))
        n_new = 0
        mixed = page.listing_type is None
        for kind, urls in by_stratum.items():
            if mixed and len(urls) > PER_INDEX_CAP:
                urls = self.rng.sample(urls, PER_INDEX_CAP)
            cur = self.con.executemany(
                "INSERT OR IGNORE INTO frontier (url, source, listing_type, property_type, rnd, lastmod) VALUES (?,?,?,?,?,?)",
                [(u, self.source, kind[0], kind[1], self.rng.random(), lm) for u, lm in urls])
            n_new += cur.rowcount
        if mixed:
            self.con.executemany(
                "INSERT OR REPLACE INTO volume (source, index_url, listing_type, property_type, n, n_fresh) VALUES (?,?,?,?,?,?)",
                [(self.source, url, k[0], k[1], c[0], c[1]) for k, c in counts.items()])
        self.con.execute(
            "UPDATE index_pages SET status='done', n_listings=?, n_new=?, total=?, fetched_at=? WHERE url=?",
            (len(res.listings), n_new, res.total, now_iso(), url))
        self.con.commit()

    # -- detail pages
    def do_detail(self, row) -> None:
        url = row["url"]
        status = "done"
        try:
            r = self.fetch(url)
        except PermissionError:
            r, status = None, "robots"
        if r is None and status == "done":
            status = "gone"
        if r is not None:
            parsed = None
            try:
                parsed = self.mod.parse(url, r.content.decode("utf-8", "ignore"))
            except Exception as e:  # noqa: BLE001 - one odd page must not stop the crawl
                log(f"[{self.source}] parse error {url}: {e!r}")
                status = "error"
            if parsed:
                parsed["url"] = url
                extra = parsed.get("extra") or {}
                cols = LISTING_COLS + ["extra"]
                vals = [parsed.get(c) for c in LISTING_COLS] + [json.dumps(extra, ensure_ascii=False) if extra else None]
                self.con.execute(
                    f"INSERT OR REPLACE INTO listings ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", vals)
            elif status == "done":
                status = "skip"                 # type out of scope / no price / page redirected
        self.con.execute("UPDATE frontier SET status=?, tries=tries+1, fetched_at=? WHERE url=?",
                         (status, now_iso(), url))
        self.con.commit()

    # -- scheduling
    def counts(self) -> dict[tuple[str, str], int]:
        return {(r[0], r[1]): r[2] for r in self.con.execute(
            "SELECT listing_type, property_type, COUNT(*) FROM listings WHERE source=? GROUP BY 1,2", (self.source,))}

    def next_action(self, fill: bool):
        row = self.con.execute(
            "SELECT * FROM index_pages WHERE source=? AND status='pending' AND listing_type IS NULL ORDER BY rnd LIMIT 1",
            (self.source,)).fetchone()
        if row:
            return "index", row
        have = self.counts()
        if sum(have.values()) >= self.target:
            return None
        if fill:
            order = list(QUOTA_SHARE)           # fill the rest of the target by stratum priority
        else:
            order = sorted((k for k in self.quota if have.get(k, 0) < self.quota[k]),
                           key=lambda k: have.get(k, 0) / self.quota[k])
        for lt, pt in order:
            row = self.con.execute(
                "SELECT * FROM frontier WHERE source=? AND status='pending' AND listing_type=? AND property_type=? "
                "AND tries<? ORDER BY rnd LIMIT 1", (self.source, lt, pt, MAX_TRIES)).fetchone()
            if row:
                return "detail", row
            row = self.con.execute(
                "SELECT * FROM index_pages WHERE source=? AND status='pending' AND listing_type=? AND property_type=? "
                "ORDER BY (url LIKE '%.xml') DESC, (page=1) DESC, rnd LIMIT 1", (self.source, lt, pt)).fetchone()
            if row:
                return "index", row
        return None

    def run(self) -> None:
        try:
            self.seed()
            fill = False
            while True:
                if STOP_FILE.exists():
                    log(f"[{self.source}] stopping: STOP file exists")
                    break
                if self.max_requests is not None and self.requests >= self.max_requests:
                    log(f"[{self.source}] stopping: limit of {self.max_requests} requests")
                    break
                action = self.next_action(fill)
                if action is None:
                    if not fill and sum(self.counts().values()) < self.target:
                        fill = True
                        continue
                    log(f"[{self.source}] finished: target reached or frontier exhausted")
                    break
                kind, row = action
                (self.do_index if kind == "index" else self.do_detail)(row)
                if self.requests % 50 == 0:
                    have = self.counts()
                    log(f"[{self.source}] requests={self.requests} listings={sum(have.values())} "
                        + " ".join(f"{lt[0]}-{pt[:4]}={n}" for (lt, pt), n in sorted(have.items())))
        except Blocked as e:
            log(f"[{self.source}] BLOCKED, stopping on this site: {e}")
            self.con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (f"blocked_{self.source}", f"{now_iso()} {e}"))
            self.con.commit()
        except Exception as e:  # noqa: BLE001
            log(f"[{self.source}] FAILED: {e!r}")
            raise
        finally:
            self.fetcher.close()
            self.con.close()


# ---------------------------------------------------------------- coordinate precision
def fix_geo(con: sqlite3.Connection) -> dict:
    """Reset `geo_precision` where the point is really an area centroid, not the listing's location.

    1. Coordinate matches (< ~20 m) a district/city centroid known from Rumah123
       (99.co is in the same group and uses the same points) -> 'district' / 'city'.
    2. Coordinate (5 decimals) shared by >= 3 non-apartment listings from the same source
       -> 'shared_point' (centroid of an unknown area/cluster; not a parcel point).
    3. 99.co 'unverified' rows whose district is known from Rumah123 and whose pin is NOT that
       district/city centroid -> 'listing'. The rest stay 'unverified'.
    Safe to run repeatedly."""
    tol = 2e-4
    cells: dict[tuple[int, int], list[tuple[float, float, str]]] = {}
    by_name: dict[tuple[str, str], tuple[float, float]] = {}

    def add(lat, lon, level):
        cells.setdefault((round(lat * 1000), round(lon * 1000)), []).append((lat, lon, level))

    def lookup(lat, lon):
        ci, cj = round(lat * 1000), round(lon * 1000)
        best = None
        for i in (ci - 1, ci, ci + 1):
            for j in (cj - 1, cj, cj + 1):
                for la, lo, level in cells.get((i, j), ()):
                    if abs(la - lat) < tol and abs(lo - lon) < tol and best != "district":
                        best = level
        return best

    for r in con.execute("SELECT city, district, city_lat, city_lon, extra FROM listings WHERE source='rumah123'"):
        if r["city_lat"] is not None:
            add(r["city_lat"], r["city_lon"], "city")
        e = json.loads(r["extra"] or "{}")
        if e.get("district_lat") is not None:
            add(e["district_lat"], e["district_lon"], "district")
            if r["city"] and r["district"]:
                by_name[(r["city"].lower(), r["district"].lower())] = (e["district_lat"], e["district_lon"])
    shared: dict[tuple[str, float, float], int] = {}
    for r in con.execute("SELECT source, lat, lon FROM listings WHERE lat IS NOT NULL AND property_type<>'apartment'"):
        k = (r["source"], round(r["lat"], 5), round(r["lon"], 5))
        shared[k] = shared.get(k, 0) + 1
    changed = {"centroid": 0, "shared": 0, "verified": 0}
    rows = con.execute("SELECT url, source, property_type, city, district, lat, lon, geo_precision FROM listings "
                       "WHERE geo_precision IN ('listing', 'unverified') AND lat IS NOT NULL").fetchall()
    for r in rows:
        level = lookup(r["lat"], r["lon"]) if r["source"] in ("99co", "rumah123") else None
        if level:
            changed["centroid"] += 1
        elif r["property_type"] != "apartment" and shared.get((r["source"], round(r["lat"], 5), round(r["lon"], 5)), 0) >= 3:
            level = "shared_point"
            changed["shared"] += 1
        elif (r["geo_precision"] == "unverified" and r["city"] and r["district"]
              and (r["city"].lower(), r["district"].lower()) in by_name):
            level = "listing"       # district is known and this pin is not its centroid
            changed["verified"] += 1
        if level:
            con.execute("UPDATE listings SET geo_precision=? WHERE url=?", (level, r["url"]))
    con.commit()
    return changed


def print_stats(con: sqlite3.Connection) -> None:
    print("== listings per source/stratum")
    for r in con.execute("SELECT source, listing_type, property_type, COUNT(*) n, SUM(lat IS NOT NULL) geo, "
                         "SUM(geo_precision='listing') pin FROM listings GROUP BY 1,2,3 ORDER BY 1,2,3"):
        print(f"  {r['source']:<12} {r['listing_type']:<5} {r['property_type']:<10} n={r['n']:<6} lat/lon={r['geo']:<6} listing-precision={r['pin']}")
    print("== frontier per source/status")
    for r in con.execute("SELECT source, status, COUNT(*) n FROM frontier GROUP BY 1,2 ORDER BY 1,2"):
        print(f"  {r['source']:<12} {r['status']:<8} {r['n']}")
    print("== index pages per source/status")
    for r in con.execute("SELECT source, status, COUNT(*) n FROM index_pages GROUP BY 1,2 ORDER BY 1,2"):
        print(f"  {r['source']:<12} {r['status']:<8} {r['n']}")
    print("== URL volume in sitemaps (n / n with a fresh lastmod)")
    for r in con.execute("SELECT source, listing_type, property_type, SUM(n) n, SUM(n_fresh) f, COUNT(*) files "
                         "FROM volume GROUP BY 1,2,3 ORDER BY 1,2,3"):
        print(f"  {r['source']:<12} {r['listing_type']:<5} {r['property_type']:<10} {r['n']:>9} / {r['f']:>9}  ({r['files']} files)")
    print("== totals claimed by nationwide search pages (page 1)")
    for r in con.execute("SELECT source, url, total FROM index_pages WHERE total IS NOT NULL AND page=1 "
                         "AND url NOT LIKE '%.xml' AND LENGTH(url) - LENGTH(REPLACE(url, '/', '')) <= 5 ORDER BY 1,2"):
        print(f"  {r['source']:<12} {r['total']:>9}  {r['url']}")
    for r in con.execute("SELECT key, value FROM meta"):
        print("  meta", r["key"], r["value"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--portals", default=",".join(ADAPTERS), help="comma-separated list: " + ", ".join(ADAPTERS))
    ap.add_argument("--target", type=int, default=3000, help="number of listings per portal")
    ap.add_argument("--max-requests", type=int, default=None, help="request limit per portal (for testing)")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--fix-geo", action="store_true")
    args = ap.parse_args()

    con = connect()
    if args.stats or args.fix_geo:
        if args.fix_geo:
            print("fix_geo:", fix_geo(con))
        print_stats(con)
        con.close()
        return
    con.close()

    names = [n.strip() for n in args.portals.split(",") if n.strip()]
    unknown = [n for n in names if n not in ADAPTERS]
    if unknown:
        sys.exit(f"unknown portal: {unknown}")
    log(f"start: portals={names} target={args.target} db={DB_PATH}")
    workers = [PortalWorker(ADAPTERS[n], args.target, args.max_requests) for n in names]
    for w in workers:           # sqlite connection was created in the main thread -> close & reopen in the worker thread
        w.con.close()

    def run(w: PortalWorker) -> None:
        w.con = connect()
        w.run()

    threads = [threading.Thread(target=run, args=(w,), name=w.source, daemon=True) for w in workers]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(1.0)
    except KeyboardInterrupt:
        STOP_FILE.touch()
        log("Ctrl-C: waiting for workers to stop")
        for t in threads:
            t.join(timeout=120)
        STOP_FILE.unlink(missing_ok=True)
    con = connect()
    log(f"fix_geo: {fix_geo(con)}")
    print_stats(con)
    con.close()


if __name__ == "__main__":
    main()
