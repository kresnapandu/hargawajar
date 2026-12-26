"""Collect currently published property auction lots from lelang.go.id (DJKN / KPKNL).

Source: the public JSON API the lelang.go.id single-page app itself calls
(https://api.lelang.go.id/api/v1/landing-page/...). No login, no key.

Stages (all resumable):
  1. list   - page through the catalogue per category  -> raw/list/<cat>_p<NNNN>.json
  2. detail - one request per lot                      -> raw/detail/<lotLelangId>.json
  3. bids   - current highest bid snapshot (batched)   -> raw/bids/bids_<date>.json
  4. build  - tidy CSV                                 -> lots.csv

Privacy: seller / organizer blocks (person names, phone numbers, office addresses), photo
metadata and certificate numbers are dropped BEFORE anything is written to disk. Only a coarse
seller class (bank / government / court / other) is kept.

Usage:
  python gt_transactions_state_auctions.py            # all stages
  python gt_transactions_state_auctions.py --stage build
  python gt_transactions_state_auctions.py --max-pages 1 --max-details 5   # smoke test
Each calendar day the list stage writes a NEW snapshot under raw/list/<YYYYMMDD>/ (older snapshots
are kept), so re-running on later days accumulates lots. The catalogue only shows live lots, but
penawaran-tertinggi still answers for closed lots, so the bids stage run AFTER a lot's end date
captures its final highest bid (0 = no bid recorded / not an open-bidding lot).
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

API = "https://api.lelang.go.id/api/v1/landing-page"
UA = "hargawajar-research/0.1"
OUT = Path(__file__).resolve().parents[2] / "data/lake/gt_transactions/lelang_go_id"
CATEGORIES = ["Tanah", "Rumah", "Ruko", "Apartemen", "Toko", "Gudang", "Hotel dan Villa", "Pabrik"]
DELAY = 1.2
PAGE_SIZE = 100

_session = requests.Session()
_session.headers["User-Agent"] = UA
_last = 0.0


class Blocked(RuntimeError):
    pass


def get(path: str, params=None):
    """Rate-limited GET. Stops hard on 403/429 (RULES.md: do not evade)."""
    global _last
    for attempt in range(4):
        wait = DELAY - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.time()
        try:
            r = _session.get(f"{API}/{path}", params=params, timeout=60)
        except requests.RequestException as e:
            print(f"  net error {e!r}, retry {attempt}", flush=True)
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code in (403, 429):
            raise Blocked(f"HTTP {r.status_code} on {r.url} - stopping")
        if r.status_code == 404:
            return None
        if r.status_code >= 500:
            print(f"  HTTP {r.status_code}, retry {attempt}", flush=True)
            time.sleep(15 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    return None


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def slug(cat: str) -> str:
    return re.sub(r"[^a-z]+", "_", cat.lower()).strip("_")


LIST_KEEP = ("id", "lotLelangId", "namaLotLelang", "nilaiLimit", "uangJaminan", "tanggalBatasJaminan",
             "namaLokasi", "namaUnitKerja", "tglMulaiLelang", "tglSelesaiLelang", "status", "caraPenawaran")


def stage_list(max_pages: int | None, refresh: bool) -> None:
    for cat in CATEGORIES:
        page, total_pages = 1, None
        while True:
            f = OUT / "raw" / "list" / f"{dt.date.today():%Y%m%d}" / f"{slug(cat)}_p{page:04d}.json"
            if f.exists() and not refresh:
                d = json.loads(f.read_text(encoding="utf-8"))
            else:
                d = get("katalog-lot-lelang", {"page": page, "limit": PAGE_SIZE, "namakategori[]": cat})
                if not d or not d.get("data"):
                    break
                d = {"category": cat, "fetched": dt.datetime.now().isoformat(timespec="seconds"),
                     "page": d.get("page"), "totalPage": d.get("totalPage"), "totalItem": d.get("totalItem"),
                     "data": [{k: x.get(k) for k in LIST_KEEP} for x in d["data"]]}
                write_json(f, d)
                print(f"list {cat} page {page}/{d['totalPage']} ({d['totalItem']} lots)", flush=True)
            total_pages = d.get("totalPage") or page
            if page >= total_pages or (max_pages and page >= max_pages):
                break
            page += 1


def iter_list():
    seen = set()
    for f in sorted((OUT / "raw" / "list").rglob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for x in d["data"]:
            if x["lotLelangId"] not in seen:
                seen.add(x["lotLelangId"])
                x["category"] = d["category"]
                yield x


def seller_class(name: str | None) -> str:
    n = (name or "").lower()
    if not n:
        return ""
    if re.search(r"\bbank\b|bpr\b|bprs\b|syariah|finance|pegadaian|pnm\b|koperasi|ventura", n):
        return "bank_or_lender"
    if re.search(r"pengadilan|kejaksaan|kepolisian|kpk\b|kurator|pailit", n):
        return "court_or_enforcement"
    if re.search(r"kpp\b|pajak|bea cukai|kpknl|djkn|kementerian|pemerintah|dinas|badan|pemkab|pemkot|provinsi|"
                 r"kabupaten|kota |universitas|bumn|persero", n):
        return "government"
    return "other"


DOC = re.compile(r"SHMA?SRS|SHM\s*SRS|SHGB|SHGU|SHM|SHP|HGB|HGU|AJB|PPJB|GIRIK|LETTER\s*C|SKGR|SPORADIK|HAK MILIK|HAK GUNA BANGUNAN|HAK PAKAI", re.I)


def doc_type(s) -> str:
    """Certificate TYPE only - certificate numbers are never stored."""
    m = DOC.search(s or "")
    return re.sub(r"\s+", " ", m.group(0).upper()) if m else ("OTHER" if s else "")


def sanitize_detail(d: dict) -> dict:
    """Keep only non-personal fields."""
    c = d.get("content") or {}
    barangs = []
    for b in c.get("barangs") or []:
        barangs.append({
            "jenisBarang": (b.get("jenisBarang") or {}).get("nama"),
            "jenisObjek": (b.get("jenisObjek") or {}).get("nama"),
            "buktiKepemilikan": doc_type(b.get("buktiKepemilikan")),
            "buktiKepemilikanTgl": b.get("buktiKepemilikanTgl"),
            "alamat": b.get("alamat"),
            "luas": b.get("luas"),
            "nama": b.get("nama"),
        })
    out = {k: d.get(k) for k in ("id", "lotLelangId", "kodeLot", "namaLotLelang", "nilaiLimit", "uangJaminan",
                                 "tanggalBatasJaminan", "namaLokasi", "namaUnitKerja", "tglMulaiLelang",
                                 "tglSelesaiLelang", "status", "caraPenawaran", "views")}
    out["barangs"] = barangs
    out["sellerClass"] = seller_class((c.get("seller") or {}).get("namaOrganisasiPenjual"))
    out["fetched"] = dt.datetime.now().isoformat(timespec="seconds")
    return out


def stage_detail(max_details: int | None) -> None:
    lots = list(iter_list())
    todo = [x for x in lots if not (OUT / "raw" / "detail" / f"{x['lotLelangId']}.json").exists()]
    print(f"detail: {len(lots)} lots listed, {len(todo)} to fetch", flush=True)
    if max_details:
        todo = todo[:max_details]
    gone = 0
    for i, x in enumerate(todo, 1):
        lid = x["lotLelangId"]
        d = get(f"info/{lid}")
        if not d or not d.get("data"):
            gone += 1
            write_json(OUT / "raw" / "detail" / f"{lid}.json", {"lotLelangId": lid, "missing": True})
        else:
            write_json(OUT / "raw" / "detail" / f"{lid}.json", sanitize_detail(d["data"]))
        if i % 100 == 0:
            print(f"detail {i}/{len(todo)} (no-longer-published: {gone})", flush=True)
    print(f"detail done: fetched {len(todo)}, missing {gone}", flush=True)


def stage_bids() -> None:
    ids = [x["lotLelangId"] for x in iter_list()]
    out = {}
    for i in range(0, len(ids), 9):
        d = get("penawaran-tertinggi", [("lotLelangs[]", j) for j in ids[i:i + 9]])
        for r in (d or {}).get("data") or []:
            out[r["lotLelangId"]] = r.get("latestBid")
        if (i // 9) % 100 == 0:
            print(f"bids {i}/{len(ids)}", flush=True)
    f = OUT / "raw" / "bids" / f"bids_{dt.date.today():%Y%m%d}.json"
    write_json(f, {"fetched": dt.datetime.now().isoformat(timespec="seconds"), "latestBid": out})
    print(f"bids: {len(out)} lots, {sum(1 for v in out.values() if v)} with a bid > 0", flush=True)


TAG = re.compile(r"<[^>]+>")
NAME = re.compile(r"\b(a\.?\s?n\.?|atas nama|an\.)\s+[^,;()]+", re.I)


def clean(s) -> str:
    s = TAG.sub("", s or "").replace("\r", " ").replace("\n", " ")
    s = NAME.sub("a.n. [dihapus]", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_addr(a: str) -> dict:
    def grab(pat):
        m = re.search(pat + r"\s*[.:\s]\s*([^,;.|]+?)(?=\s+(?:kec|kab|kota|prov)|[,;.|]|$)", a, re.I)
        return m.group(2).strip() if m else ""
    return {
        "village": grab(r"\b(kelurahan|kel|desa|ds|kampung|nagari|gampong)"),
        "district": grab(r"\b(kecamatan|kec|distrik)"),
        "city": grab(r"\b(kabupaten|kab|kota administrasi|kota adm|kota)"),
        "province": grab(r"\b(provinsi|prov|propinsi)"),
    }


def stage_build() -> None:
    bids = {}
    for f in sorted((OUT / "raw" / "bids").glob("bids_*.json")):
        for k, v in json.loads(f.read_text(encoding="utf-8"))["latestBid"].items():
            if v:
                bids[k] = v
    cols = ["lot_id", "kode_lot", "category", "title", "nilai_limit_idr", "uang_jaminan_idr", "land_area_m2_total",
            "building_area_m2_title", "limit_per_m2_land", "n_items", "item_types", "ownership_docs", "address",
            "village", "district", "city", "province", "lokasi", "kpknl", "auction_start", "auction_end",
            "deposit_deadline", "status", "bid_method", "seller_class", "latest_bid_idr", "views", "fetched"]
    n = 0
    tmp = OUT / "lots.csv.part"
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for x in iter_list():
            f = OUT / "raw" / "detail" / f"{x['lotLelangId']}.json"
            d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
            if d.get("missing"):
                d = {}
            src = {**x, **d}
            bs = d.get("barangs") or []
            area = 0.0
            for b in bs:
                try:
                    area += float(b.get("luas") or 0)
                except ValueError:
                    pass
            title = clean(src.get("namaLotLelang"))
            m = re.search(r"(?:luas bangunan|LB)\s*[:.]?\s*([\d.,]+)\s*m", title, re.I)
            addr = clean(" | ".join(dict.fromkeys(b.get("alamat") or "" for b in bs)))
            limit = float(src.get("nilaiLimit") or 0)
            row = {
                "lot_id": x["lotLelangId"], "kode_lot": d.get("kodeLot", ""), "category": x["category"],
                "title": title, "nilai_limit_idr": int(limit), "uang_jaminan_idr": int(float(src.get("uangJaminan") or 0)),
                "land_area_m2_total": area or "", "building_area_m2_title": m.group(1) if m else "",
                "limit_per_m2_land": round(limit / area) if area else "",
                "n_items": len(bs) or "",
                "item_types": "; ".join(dict.fromkeys(b.get("jenisBarang") or "" for b in bs)),
                "ownership_docs": "; ".join(dict.fromkeys(b.get("buktiKepemilikan") or "" for b in bs)),
                "address": addr, **parse_addr(addr),
                "lokasi": src.get("namaLokasi"), "kpknl": src.get("namaUnitKerja"),
                "auction_start": src.get("tglMulaiLelang"), "auction_end": src.get("tglSelesaiLelang"),
                "deposit_deadline": src.get("tanggalBatasJaminan"), "status": src.get("status"),
                "bid_method": src.get("caraPenawaran"), "seller_class": d.get("sellerClass", ""),
                "latest_bid_idr": bids.get(x["lotLelangId"], ""), "views": d.get("views", ""),
                "fetched": d.get("fetched", ""),
            }
            w.writerow(row)
            n += 1
    tmp.replace(OUT / "lots.csv")
    print(f"build: wrote {n} rows -> {OUT / 'lots.csv'}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["all", "list", "detail", "bids", "build"], default="all")
    ap.add_argument("--max-pages", type=int)
    ap.add_argument("--max-details", type=int)
    ap.add_argument("--refresh-list", action="store_true")
    a = ap.parse_args()
    try:
        if a.stage in ("all", "list"):
            stage_list(a.max_pages, a.refresh_list)
        if a.stage in ("all", "detail"):
            stage_detail(a.max_details)
        if a.stage in ("all", "bids"):
            stage_bids()
    except Blocked as e:
        print(f"BLOCKED: {e}", flush=True)
        stage_build()
        return 2
    if a.stage in ("all", "build"):
        stage_build()
    return 0


if __name__ == "__main__":
    sys.exit(main())
