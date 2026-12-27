"""Foreclosed and voluntary-sale property from bank catalogues other than Mandiri.

Sources (public pages, no login):
  cimb     - www.cimbniaga.co.id/id/lelang: the page embeds the whole catalogue (1 request)
  rumah123 - www.rumah123.com/aset-bank/cari/?page=N: several banks' official asset accounts
             (robots.txt allows the path; /api and filter parameters are never requested)
  jatim    - lelang.bankjatim.co.id/DaftarPenjualan: the anonymous call the page itself makes.
             Titles are not stored because some contain a person's name.

Personal data (officer names, phones, e-mails, image paths, which can contain debtor names) is
dropped BEFORE anything is written to disk.

Usage:  python gt_transactions_bank_catalogues.py cimb|rumah123|jatim [--max-pages N]
Output: data/lake/gt_transactions/<source>_assets/{raw/<YYYYMMDD>/*.json, assets.csv}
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

from hargawajar.scrape.extra_common import flight_text, json_after

UA = "hargawajar-research/0.1"
ROOT = Path(__file__).resolve().parents[2] / "data/lake/gt_transactions"
TODAY = f"{dt.date.today():%Y%m%d}"
PHONE = re.compile(r"(\+?62|\b0)[\d\s\-]{8,}")
NAME = re.compile(r"\b(a\.\s?n\.?|atas nama|an\.)\s+[^,;()]+", re.I)
TYPES = {"rumah": "house", "ruko": "shophouse", "tanah": "land", "apartment": "apartment", "apartemen": "apartment"}

session = requests.Session()
session.headers["User-Agent"] = UA


class Blocked(RuntimeError):
    pass


def get(url: str) -> str:
    """GET a full HTML page; stops at once when the site refuses."""
    for attempt in range(4):
        try:
            r = session.get(url, timeout=60)
        except requests.RequestException as e:
            print(f"  net error {type(e).__name__}, retry {attempt}", flush=True)
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code in (401, 403, 429):
            raise Blocked(f"HTTP {r.status_code} on {url}")
        if r.status_code == 200 and "</html>" in r.text[-200:]:
            return r.text
        print(f"  HTTP {r.status_code} or incomplete page, retry {attempt}", flush=True)
        time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"no complete response from {url}")


def clean(s) -> str:
    s = NAME.sub("[name]", PHONE.sub("[phone]", re.sub(r"<[^>]+>", " ", str(s or ""))))
    return re.sub(r"\s+", " ", s).strip()


def num(v):
    """'1.200.000.000' / '72,5' -> float (Indonesian separators)."""
    s = re.sub(r"[^\d.,]", "", str(v or ""))
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s) or None
    except ValueError:
        return None


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def write_csv(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(".part")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    print(f"wrote {len(rows)} rows -> {path}", flush=True)


CIMB_KEEP = ("kode_asset", "title_asset", "type_asset", "jenis_penjualan", "luas_tanah", "luas_bangunan",
             "jumlah_lantai", "provinsi_atau_kota", "kabupaten_atau_kotamadya", "kecamatan_atau_desa",
             "alamat_lengkap", "lokasi_KPKNL", "lokasi_gmaps", "document_atau_sertifikat", "harga_penawaran",
             "setoran_minimum", "tanggal_lelang", "tanggal_input", "keterangan_penjualan", "kondisi_asset")


def cimb(_max_pages) -> None:
    out = ROOT / "cimb_assets"
    t = get("https://www.cimbniaga.co.id/id/lelang")
    m = re.search(r'dataLelangAutocomplete = JSON\.parse\("((?:[^"\\]|\\.)*)"\)', t)
    if not m:
        raise RuntimeError("the embedded catalogue was not found; the page layout changed")
    s = re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", m.group(1)).replace("\\'", "'").replace("\\-", "-")
    items = [{k: clean(x.get(k)) for k in CIMB_KEEP} for x in json.loads(json.loads(f'"{s}"'))]
    write_json(out / "raw" / TODAY / "catalogue.json", items)
    write_csv(out / "assets.csv", [{
        # The code starts with debtor initials; the numeric tail alone is kept as the identifier.
        "asset_id": re.sub(r"^[A-Z]+", "", x["kode_asset"]) + f"-{i}", "property_type": TYPES.get(x["type_asset"].lower()),
        "sale_method": x["jenis_penjualan"], "price_idr": num(x["harga_penawaran"]),
        "land_area_m2": num(x["luas_tanah"]), "building_area_m2": num(x["luas_bangunan"]),
        "province": x["provinsi_atau_kota"], "city": x["kabupaten_atau_kotamadya"],
        "district": x["kecamatan_atau_desa"], "address": x["alamat_lengkap"], "maps_url": x["lokasi_gmaps"],
        "certificate": x["document_atau_sertifikat"].upper(), "kpknl": x["lokasi_KPKNL"],
        "auction_date": x["tanggal_lelang"], "listed_at": x["tanggal_input"], "condition": x["kondisi_asset"],
    } for i, x in enumerate(items)])


def attr(p: dict, key: str):
    v = (p.get("attributes") or {}).get(key)
    return (v.get("formattedValue") or v.get("value")) if isinstance(v, dict) else None


def rumah123_row(p: dict) -> dict:
    loc, pin, price = p.get("location") or {}, p.get("locationPin") or {}, p.get("price") or {}
    when = (p.get("time") or {}).get("posted")
    return {
        "asset_id": (p.get("originId") or {}).get("formattedValue"),
        "url": "https://www.rumah123.com" + (p.get("slug") or ""),
        "property_type": TYPES.get(str((p.get("propertyType") or {}).get("formattedValue")).lower()),
        "seller": (p.get("agent") or {}).get("name") if ((p.get("agent") or {}).get("organization") or {}).get("name") == "Aset Bank" else "",
        "title": clean(p.get("title")), "price_idr": price.get("offer"), "price_drop": json.dumps(p.get("priceDrop")),
        "flags": "; ".join(f.get("label") or "" for f in p.get("additionalFlags") or []),
        "auction": json.dumps(p.get("auction")),
        "land_area_m2": num(re.sub(r"m²", "", str(attr(p, "landSize") or ""))),
        "building_area_m2": num(re.sub(r"m²", "", str(attr(p, "buildingSize") or ""))),
        "bedrooms": attr(p, "bedrooms"), "bathrooms": attr(p, "bathrooms"), "floors": attr(p, "floors"),
        "certificate": attr(p, "certification"), "condition": attr(p, "conditions"),
        "province": (loc.get("province") or {}).get("name"), "city": (loc.get("city") or {}).get("name"),
        "district": (loc.get("district") or {}).get("name"),
        "latitude": pin.get("latitude"), "longitude": pin.get("longitude"),
        "posted_at": dt.datetime.fromtimestamp(when, dt.timezone.utc).isoformat() if when else "",
    }


def rumah123(max_pages) -> None:
    out, page, pages = ROOT / "rumah123_bank_assets", 1, None
    rows: dict[str, dict] = {}
    while pages is None or page <= min(pages, max_pages or pages):
        f = out / "raw" / TODAY / f"p{page:04d}.json"
        if f.exists():
            d = json.loads(f.read_text(encoding="utf-8"))
        else:
            t = flight_text(get(f"https://www.rumah123.com/aset-bank/cari/?page={page}"))
            pg, found = json_after(t, '"pagination":'), json_after(t, '"mainSearchList":')
            if not pg or not found:
                raise RuntimeError(f"page {page}: search payload not found")
            d = {"pagination": pg, "rows": [rumah123_row(p) for p in found.get("properties") or []]}
            write_json(f, d)
            time.sleep(5)
        pages = d["pagination"]["pageCount"]
        rows.update({r["asset_id"]: r for r in d["rows"]})
        if page % 20 == 0 or page == 1:
            print(f"page {page}/{pages}, {len(rows)} assets of {d['pagination']['totalCount']}", flush=True)
        page += 1
    write_csv(out / "assets.csv", list(rows.values()))


JATIM = "https://lelang.bankjatim.co.id"
JATIM_API = "aSVIaKYK_aT96ORBOm8olw"           # version of the page's list call (sent by the page itself)
JATIM_TYPES = {"RUMAH": "house", "RUKO": "shophouse", "APARTEMEN": "apartment", "TANAH DATAR": "land"}


def jatim(max_pages) -> None:
    """Page through the list with the same anonymous request the public page sends."""
    out, size, start = ROOT / "jatim_assets", 15, 0
    session.headers["X-CSRFToken"] = "T6C+9iB49TLra4jEsMeSckDMNhQ="   # OutSystems' fixed token for visitors without login
    ver = session.get(f"{JATIM}/moduleservices/moduleversioninfo", timeout=60).json()["versionToken"]
    empty = {"List": [], "EmptyListItem": {"Value": "", "Text": ""}}
    rows = []
    while not max_pages or start < max_pages * size:
        f = out / "raw" / TODAY / f"s{start:05d}.json"
        if f.exists():
            batch = json.loads(f.read_text(encoding="utf-8"))
        else:
            variables = {
                "FilterData": {"kategori": "", "metode_penjualan": "", "search": "", "end_date_lelang": "1900-01-01",
                               "start_date_lelang": "1900-01-01", "harga_max": "0", "harga_min": "0", "kota": empty,
                               "kpknl": empty, "properti": empty, "provinsi": empty},
                "isLoading": False, "StartIndex": start, "MaxRecords": size, "TableSort": "harga_terendah", "selectedKategori": "",
                "search": "", "_searchInDataFetchStatus": 1, "kategori": "", "_kategoriInDataFetchStatus": 1,
                "kota": "", "_kotaInDataFetchStatus": 1, "provinsi": "", "_provinsiInDataFetchStatus": 1,
                "tipe_properti": "", "_tipe_propertiInDataFetchStatus": 1, "metode_Penjualan": "",
                "_metode_PenjualanInDataFetchStatus": 1, "harga_min": "", "_harga_minInDataFetchStatus": 1,
                "harga_max": "", "_harga_maxInDataFetchStatus": 1}
            r = session.post(f"{JATIM}/screenservices/JLelangWebsiteExternal/MainFlow/DaftarPenjualan/DataActionGetPenjualan",
                             json={"versionInfo": {"moduleVersion": ver, "apiVersion": JATIM_API},
                                   "viewName": "MainFlow.DaftarPenjualan", "screenData": {"variables": variables}}, timeout=90)
            if r.status_code in (401, 403, 429):
                raise Blocked(f"HTTP {r.status_code} on the list call")
            r.raise_for_status()
            body = r.json()
            if body.get("exception") or "Data" not in body.get("data", {}):
                raise RuntimeError(f"list call failed: {str(body)[:300]}")
            batch = [{k: v for k, v in x.items() if k not in ("image", "deskripsi", "list_benefit")}
                     for x in body["data"]["Data"]["List"]]
            write_json(f, batch)
            time.sleep(1.5)
        if not batch:
            break
        rows += batch
        start += size
    print(f"{len(rows)} records", flush=True)
    write_csv(out / "assets.csv", [{
        "asset_id": f"{x['unique']}", "property_type": JATIM_TYPES.get(x["jenis_properti"], ""),
        "category": x["jenis_properti"], "sale_method": x["jenis_lelang"], "price_idr": num(x["price"].split(".")[0]),
        "land_area_m2": num(x["detail_agunan"]["luas_tanah"]), "building_area_m2": num(x["detail_agunan"]["luas_bangunan"]),
        "province": x["detail_agunan"]["provinsi"], "city": x["detail_agunan"]["kota"],
        "district": x["detail_agunan"]["kecamatan"], "kpknl": x["kpknl"],
        "date": x["tanggal_publish"],               # auction date, or publication date for direct sales
    } for x in rows if x["kategori_lelang"] == "Tanah Bangunan"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source", choices=["cimb", "rumah123", "jatim"])
    ap.add_argument("--max-pages", type=int)
    a = ap.parse_args()
    try:
        {"cimb": cimb, "rumah123": rumah123, "jatim": jatim}[a.source](a.max_pages)
    except Blocked as e:
        sys.exit(f"BLOCKED: {e} - stopping")
