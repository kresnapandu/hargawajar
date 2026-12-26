"""Bank Mandiri foreclosed-collateral catalogue (lelang.bankmandiri.co.id/weblelang).

Source: the public, unauthenticated JSON API the site's own Angular app calls
(/weblelang/api/public/assets and /assets/<uuid>). The site publishes no robots.txt (404) and its
Syarat & Ketentuan page (read 2026-12-14) has no clause on automated access or data reuse.

Stages (resumable):
  list   -> raw/list/<YYYYMMDD>/p<NNNN>.json    (100 assets per page, ~185 requests)
  detail -> raw/detail/<uuid>.json              (1 request per asset: address, lat/lon, areas)
  build  -> assets.csv

No personal data is stored: phone numbers, branch/officer contact fields and image URLs are dropped.

Usage:  python gt_transactions_mandiri_auctions.py [--stage list|detail|build|all] [--max-pages N] [--max-details N]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

import requests

API = "https://lelang.bankmandiri.co.id/weblelang/api/public"
UA = "hargawajar-research/0.1"
OUT = Path(__file__).resolve().parents[2] / "data/lake/gt_transactions/mandiri_lelang"
DELAY = 1.2
SIZE = 100

_s = requests.Session()
_s.headers["User-Agent"] = UA
_last = 0.0


class Blocked(RuntimeError):
    pass


def get(path, params=None):
    global _last
    for attempt in range(4):
        w = DELAY - (time.time() - _last)
        if w > 0:
            time.sleep(w)
        _last = time.time()
        try:
            r = _s.get(f"{API}/{path}", params=params, timeout=60)
        except requests.RequestException as e:
            print(f"  net error {e!r}, retry {attempt}", flush=True)
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code in (401, 403, 429):
            raise Blocked(f"HTTP {r.status_code} on {r.url}")
        if r.status_code == 404:
            return None
        if r.status_code >= 500:
            print(f"  HTTP {r.status_code}, retry {attempt}", flush=True)
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    return None


def wj(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


LIST_KEEP = ("id", "uuid", "code", "name", "categoryName", "assetTypeLabel", "cityName", "provinceName",
             "priceBefore", "priceAfter", "discountPercentage", "hotPriceBadge", "specs", "sellingMethods",
             "auctionScheduleDate", "eAuctionBadge")
DETAIL_KEEP = ("id", "uuid", "code", "name", "categoryName", "cityName", "provinceName", "address", "priceBefore",
               "priceAfter", "hotPriceBadge", "terjualBadge", "latitude", "longitude", "deskripsi", "briefSummary",
               "luasTanah", "luasBangunan", "customFields", "kpknlName", "visitCount", "updatedAt", "sellingMethods")


def stage_list(max_pages):
    d0 = OUT / "raw" / "list" / f"{dt.date.today():%Y%m%d}"
    page = 0
    while True:
        f = d0 / f"p{page:04d}.json"
        if f.exists():
            d = json.loads(f.read_text(encoding="utf-8"))
        else:
            d = get("assets", {"page": page, "size": SIZE, "sort": "id,asc"})
            if not d or not d.get("content"):
                break
            d = {"fetched": dt.datetime.now().isoformat(timespec="seconds"), "number": d.get("number"),
                 "totalPages": d.get("totalPages"), "totalElements": d.get("totalElements"),
                 "content": [{k: x.get(k) for k in LIST_KEEP} for x in d["content"]]}
            wj(f, d)
            if page % 10 == 0:
                print(f"list page {page + 1}/{d['totalPages']} ({d['totalElements']} assets)", flush=True)
        page += 1
        if page >= (d.get("totalPages") or 0) or (max_pages and page >= max_pages):
            break


def iter_list():
    seen = {}
    for f in sorted((OUT / "raw" / "list").rglob("*.json")):
        for x in json.loads(f.read_text(encoding="utf-8"))["content"]:
            seen[x["uuid"]] = x  # latest snapshot wins
    return list(seen.values())


def stage_detail(max_details):
    lots = iter_list()
    todo = [x for x in lots if not (OUT / "raw" / "detail" / f"{x['uuid']}.json").exists()]
    print(f"detail: {len(lots)} assets listed, {len(todo)} to fetch", flush=True)
    if max_details:
        todo = todo[:max_details]
    for i, x in enumerate(todo, 1):
        d = get(f"assets/{x['uuid']}")
        rec = {"uuid": x["uuid"], "missing": True} if not d else {k: d.get(k) for k in DETAIL_KEEP}
        if d and isinstance(rec.get("customFields"), dict) and "Jenis Dokumen" in rec["customFields"]:
            rec["customFields"]["Jenis Dokumen"] = doc_type(rec["customFields"]["Jenis Dokumen"])
        if d:
            sch = d.get("auctionSchedule") or {}
            rec["auctionTime"] = sch.get("scheduleTime")
        rec["fetched"] = dt.datetime.now().isoformat(timespec="seconds")
        wj(OUT / "raw" / "detail" / f"{x['uuid']}.json", rec)
        if i % 200 == 0:
            print(f"detail {i}/{len(todo)}", flush=True)
    print(f"detail done ({len(todo)} fetched this run)", flush=True)


PHONE = re.compile(r"(\+62|\b0)[\d\s\-]{8,}")


def clean(s):
    return PHONE.sub("[tel]", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or ""))).strip()


def area(v):
    """'19.963' / '1.250,5' (Indonesian thousands dot) -> float m2."""
    if v in (None, ""):
        return ""
    if isinstance(v, (int, float)):
        return float(v)
    s = re.sub(r"[^\d.,]", "", str(v))
    if not s:
        return ""
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return ""


def doc_type(v):
    """Certificate type only (numbers dropped)."""
    m = re.match(r"\s*([A-Za-z][A-Za-z ./]*?)(?=\s*(?:no\b|nomor|nib|[:\d]|$))", v or "", re.I)
    return m.group(1).strip().upper() if m else ""


def stage_build():
    cols = ["asset_id", "uuid", "code", "name", "category", "province", "city", "address", "latitude", "longitude",
            "price_before_idr", "price_after_idr", "discount_pct", "land_area_m2", "building_area_m2",
            "ownership_doc", "selling_methods", "auction_time", "kpknl", "sold_badge", "hot_price", "summary",
            "updated_at", "visits", "fetched"]
    tmp = OUT / "assets.csv.part"
    n = nd = 0
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for x in iter_list():
            f = OUT / "raw" / "detail" / f"{x['uuid']}.json"
            d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            if d.get("missing"):
                d = {}
            nd += bool(d)
            cf = d.get("customFields") or {}
            land = area(d.get("luasTanah")) or area(cf.get("Luas Tanah (m2)"))
            bld = area(d.get("luasBangunan")) or area(cf.get("Luas Bangunan (m2)"))
            if not land:
                for sp in x.get("specs") or []:
                    if sp.get("customFieldId") == 6:
                        land = area(sp.get("value"))
            pb, pa = x.get("priceBefore"), x.get("priceAfter")
            w.writerow({
                "asset_id": x["id"], "uuid": x["uuid"], "code": x.get("code"), "name": clean(x.get("name")),
                "category": x.get("categoryName"), "province": x.get("provinceName"), "city": x.get("cityName"),
                "address": clean(d.get("address")), "latitude": d.get("latitude", ""), "longitude": d.get("longitude", ""),
                "price_before_idr": pb, "price_after_idr": pa,
                "discount_pct": round(100 * (1 - pa / pb), 1) if pb and pa else "",
                "land_area_m2": land, "building_area_m2": bld, "ownership_doc": doc_type(cf.get("Jenis Dokumen", "")),
                "selling_methods": "; ".join(x.get("sellingMethods") or []),
                "auction_time": d.get("auctionTime") or x.get("auctionScheduleDate") or "",
                "kpknl": d.get("kpknlName", ""), "sold_badge": d.get("terjualBadge", ""),
                "hot_price": x.get("hotPriceBadge"), "summary": clean(d.get("briefSummary"))[:300],
                "updated_at": d.get("updatedAt", ""), "visits": d.get("visitCount", ""), "fetched": d.get("fetched", ""),
            })
            n += 1
    tmp.replace(OUT / "assets.csv")
    print(f"build: {n} rows ({nd} with detail) -> {OUT / 'assets.csv'}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["all", "list", "detail", "build"], default="all")
    ap.add_argument("--max-pages", type=int)
    ap.add_argument("--max-details", type=int)
    a = ap.parse_args()
    try:
        if a.stage in ("all", "list"):
            stage_list(a.max_pages)
        if a.stage in ("all", "detail"):
            stage_detail(a.max_details)
    except Blocked as e:
        print(f"BLOCKED: {e} - stopping", flush=True)
        stage_build()
        return 2
    if a.stage in ("all", "build"):
        stage_build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
