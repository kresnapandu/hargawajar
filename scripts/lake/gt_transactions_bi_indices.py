"""Bank Indonesia property price indices -> tidy CSVs.

Downloads the two "data series" bundles BI links from https://www.bi.go.id/id/publikasi/laporan/Default.aspx
  shpr.zip   Survei Harga Properti Residensial (primary market) - IHPR, base 2018=100
  PPKom.zip  Perkembangan Properti Komersial - price / supply / demand indices (sale + rent)
and rebuilds:
  shpr_index.csv   city, period, segment, index_value
  ppkom_index.csv  city, period, segment, index_value, measure   (measure = price|supply|demand)

Resumable: a zip that already exists is kept (use --refresh to re-download a newer edition).
Run: C:\\dev\\hargawajar\\.venv\\Scripts\\python.exe gt_transactions_bi_indices.py [--refresh]
"""
from __future__ import annotations

import csv
import re
import sys
import time
import zipfile
from pathlib import Path

import openpyxl
import requests

UA = "hargawajar-research/0.1"
BASE = "https://www.bi.go.id/id/publikasi/laporan/Documents/"
OUT = Path(r"C:\dev\hargawajar\data\lake\gt_transactions\bi_property_indices")
RAW = OUT / "raw"
Q = {"I": 1, "II": 2, "III": 3, "IV": 4}


def download(name: str, refresh: bool) -> Path:
    dest = RAW / name
    if dest.exists() and dest.stat().st_size > 0 and not refresh:
        return dest
    RAW.mkdir(parents=True, exist_ok=True)
    r = requests.get(BASE + name, headers={"User-Agent": UA}, timeout=300)
    if r.status_code in (403, 429):
        raise SystemExit(f"blocked: HTTP {r.status_code} for {name}")
    r.raise_for_status()
    part = dest.with_suffix(".zip.part")
    part.write_bytes(r.content)
    part.replace(dest)
    print(f"downloaded {name} {dest.stat().st_size} bytes")
    time.sleep(1.2)
    return dest


def extract(zp: Path) -> list[Path]:
    d = RAW / zp.stem
    with zipfile.ZipFile(zp) as z:
        for i in z.infolist():
            if ".." in i.filename or i.filename.startswith(("/", "\\")):
                continue
            z.extract(i, d)
    return sorted(d.rglob("*.xlsx"))


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.replace(",", "."))
        except ValueError:
            return None
    return None


def periods(rows):
    """Locate the year header row + quarter row; return (first data row index, {col: 'YYYYQn'})."""
    for i, row in enumerate(rows[:15]):
        years = {c: int(str(v).strip()[:4]) for c, v in enumerate(row)
                 if v is not None and re.fullmatch(r"(19|20)\d\d\*{0,2}", str(v).strip())}
        if len(years) >= 2:
            for j in range(i + 1, i + 4):
                qrow = rows[j]
                qs = {c: re.sub(r"[^IV]", "", str(v).upper().replace("Q", "")) for c, v in enumerate(qrow) if v}
                qs = {c: q for c, q in qs.items() if q in Q}
                if len(qs) >= 4:
                    out, year = {}, None
                    for c in range(min(qs), max(qs) + 1):
                        year = years.get(c, year)
                        if c in qs and year:
                            out[c] = f"{year}Q{Q[qs[c]]}"
                    return j + 1, out
    raise ValueError("no period header found")


def label_of(row, upto):
    """(number cell?, first text label) among the columns left of the first period column."""
    has_no, text = False, None
    for v in row[:upto]:
        if v is None or str(v).strip() == "":
            continue
        s = str(v).strip()
        if re.fullmatch(r"\d+\.?", s):
            has_no = True
        elif text is None:
            text = re.sub(r"\s+", " ", s)
    return has_no, text


def parse_sheet(ws, default_city, stop_at_blank_block=False):
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    start, pcols = periods(rows)
    first = min(pcols)
    city, out = default_city, []
    for row in rows[start:]:
        has_no, text = label_of(row, first)
        if not text:
            continue
        vals = {p: num(row[c]) for c, p in pcols.items() if c < len(row)}
        vals = {p: v for p, v in vals.items() if v is not None}
        up = text.upper()
        if up.startswith(("SUMBER", "SOURCE", "KETERANGAN", "NOTE", "*", "CATATAN")):
            continue
        if has_no and default_city is None:
            city = up
            seg = "TOTAL"
        elif has_no:
            continue  # numbered group heading inside a national table (e.g. "TIPE BANGUNAN")
        else:
            seg = up
        if city is None:
            city = "NASIONAL"
        for p, v in vals.items():
            out.append((city, p, seg, v))
    return out


def build_shpr(xlsx: Path) -> int:
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    recs = parse_sheet(wb["TABEL 1"], "NASIONAL") + parse_sheet(wb["TABEL 2"], None)
    recs = [r for r in recs if 20 < r[3] < 1000]
    return write(OUT / "shpr_index.csv", ["city", "period", "segment", "index_value"], recs)


WAYBACK = ("https://web.archive.org/web/20220128200039id_/https://www.bi.go.id/id/publikasi/laporan/Documents/SHPR.zip",
           "shpr_wayback_20220128.zip")


def download_url(url: str, name: str) -> Path:
    dest = RAW / name
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    r = requests.get(url, headers={"User-Agent": UA}, timeout=300)
    if r.status_code in (403, 429):
        raise SystemExit(f"blocked: HTTP {r.status_code} for {url}")
    r.raise_for_status()
    part = dest.with_suffix(".zip.part")
    part.write_bytes(r.content)
    part.replace(dest)
    print(f"downloaded {name} {dest.stat().st_size} bytes")
    time.sleep(1.2)
    return dest


def build_shpr_old_and_splice(xlsx_old: Path) -> None:
    """2002=100 edition (2012Q1-2021Q4, archived copy) + splice onto the 2018=100 series.

    Splice: each (city, segment) 2002-base series is rescaled so that its level at the first quarter
    of the official 2018=100 series for that (city, segment) matches... the two editions do not
    overlap for cities (old ends 2021Q4, new city data start 2022Q2), so city series are instead
    rescaled to mean(2018)=100 - the definition of the new base - and 2022Q1 is left missing.
    """
    wb = openpyxl.load_workbook(xlsx_old, read_only=True, data_only=True)
    old = [r for r in parse_sheet(wb["TABEL 1"], None) if 20 < r[3] < 2000]
    write(OUT / "shpr_index_2002base.csv", ["city", "period", "segment", "index_value"], old)
    new = list(csv.reader((OUT / "shpr_index.csv").open(encoding="utf-8")))[1:]
    new = [(c, p, s_, float(v)) for c, p, s_, v in new]
    have = {(c, p, s_) for c, p, s_, _ in new}
    base = {}
    for c, p, s_, v in old:
        if p.startswith("2018"):
            base.setdefault((c, s_), []).append(v)
    out = [(c, p, s_, round(v, 4), "official_2018base") for c, p, s_, v in new]
    for c, p, s_, v in old:
        b = base.get((c, s_))
        if b and len(b) == 4 and (c, p, s_) not in have:
            out.append((c, p, s_, round(100 * v / (sum(b) / 4), 4), "rebased_from_2002base"))
    write(OUT / "shpr_index_spliced.csv", ["city", "period", "segment", "index_value", "source"], out)


def build_ppkom(xlsx: Path) -> int:
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    recs = []
    for measure, sheets in (("price", ("Tabel 1", "Tabel 2")), ("supply", ("Tabel 7", "Tabel 8")),
                            ("demand", ("Tabel 13", "Tabel 14"))):
        for s in sheets:
            cur_city, rows = "NASIONAL", parse_sheet(wb[s], None)
            for city, p, seg, v in rows:
                # un-numbered rows before the first numbered city belong to the all-cities aggregate
                if seg.startswith(("INDEKS HARGA", "INDEKS SUPPLY", "INDEKS DEMAND", "INDEKS PASOKAN", "INDEKS PERMINTAAN")):
                    seg = "TOTAL"
                recs.append((city, p, seg, v, measure))
    return write(OUT / "ppkom_index.csv", ["city", "period", "segment", "index_value", "measure"], recs)


def write(path: Path, cols, recs) -> int:
    recs = sorted(set(recs))
    tmp = path.with_suffix(".csv.part")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        w.writerows(recs)
    tmp.replace(path)
    print(f"{path.name}: {len(recs)} rows")
    return len(recs)


BIS_URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_SPP/1.0/Q.ID..?format=csv"


def build_bis(refresh: bool) -> None:
    """BIS selected residential property prices, Indonesia (source data: Bank Indonesia), 2002Q1 onward."""
    dest = RAW / "bis_spp_ID.csv"
    if refresh or not dest.exists() or dest.stat().st_size == 0:
        r = requests.get(BIS_URL, headers={"User-Agent": UA}, timeout=120)
        r.raise_for_status()
        part = dest.with_suffix(".csv.part")
        part.write_bytes(r.content)
        part.replace(dest)
        time.sleep(1.2)
    seg = {("N", "628"): "NOMINAL_INDEX_2010=100", ("R", "628"): "REAL_INDEX_2010=100",
           ("N", "771"): "NOMINAL_YOY_PCT", ("R", "771"): "REAL_YOY_PCT"}
    recs = []
    for row in csv.DictReader(dest.open(encoding="utf-8")):
        k = (row["VALUE"], row["UNIT_MEASURE"])
        if k in seg and row["OBS_VALUE"] not in ("", "NaN"):
            recs.append(("NASIONAL", row["TIME_PERIOD"].replace("-", ""), seg[k], float(row["OBS_VALUE"])))
    write(OUT / "bis_rppi_index.csv", ["city", "period", "segment", "index_value"], recs)


def main():
    refresh = "--refresh" in sys.argv
    build_shpr(extract(download("shpr.zip", refresh))[0])
    build_shpr_old_and_splice(extract(download_url(*WAYBACK))[0])
    build_ppkom(extract(download("PPKom.zip", refresh))[0])
    build_bis(refresh)


if __name__ == "__main__":
    main()
