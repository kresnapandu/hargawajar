r"""Resumable download of public regulation PDFs (Pergub/Perwal) that set or classify NJOP for PBB-P2.

Output: data/lake/gt_landvalue/njop_regulation_pdfs/<file>.pdf + manifest.csv
Skips files already present with the size recorded in manifest.csv; downloads to .part then renames.
UA hargawajar-research/0.1, >=1 s between requests; stops on a host after HTTP 403/429.
Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\gt_landvalue_njop_regulation_pdfs.py
"""
import csv, time
from pathlib import Path
from urllib.parse import urlparse
import requests

OUT = Path(r"C:\dev\hargawajar\data\lake\gt_landvalue\njop_regulation_pdfs")
# (file name, city, url)  -- descriptions are in SOURCE.md
SRC = [
    ("jakarta_jdih_14809.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/14809"),
    ("jakarta_jdih_4078.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/4078"),
    ("jakarta_jdih_9191.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/9191"),
    ("jakarta_jdih_11922.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/11922"),
    ("jakarta_jdih_3184.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/3184"),
    ("jakarta_jdih_2775.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/2775"),
    ("jakarta_jdih_2774.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/2774"),
    ("jakarta_jdih_13909.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/13909"),
    ("jakarta_jdih_13469.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/13469"),
    ("jakarta_jdih_161.pdf", "DKI Jakarta", "https://jdih.jakarta.go.id/link/download-fulltext/161"),
    ("depok_perwal_2024pw3224003.pdf", "Depok", "https://jdih.depok.go.id/uploads/FileFinalProduk/20240626151125_2024pw3224003.pdf"),
    ("depok_perwal_2025pw3224001.pdf", "Depok", "https://jdih.depok.go.id/uploads/FileFinalProduk/20250305102153_2025pw3224001.pdf"),
    ("surabaya_2024perwali3578002.pdf", "Surabaya", "https://jdih.surabaya.go.id/uploads/peraturan/2024perwali3578002.pdf"),
    ("medan_perwal_4_2020.pdf", "Medan", "https://peraturan.bpk.go.id/Download/256395/45PERWAL%20NO%204%20THN%202020%20-1.pdf"),
    ("bandung_perwal_21_2025.pdf", "Bandung", "https://peraturan.bpk.go.id/Download/406298/Perwal%20bandung%2021%202025.pdf"),
    ("bpk_403948_perwali_26_2025.pdf", "?", "https://peraturan.bpk.go.id/Download/403948/PERWALI%20TAHUN%202025%20NO%2026.pdf"),
    ("batam_perwali_25_2025.pdf", "Batam", "https://peraturan.bpk.go.id/Download/407360/Perwali%20Batam%20No%2025%20Tahun%202025.pdf"),
    ("bpk_372040_perwali_7_2024.pdf", "?", "https://peraturan.bpk.go.id/Download/372040/Perwali%20No.%207%20Tahun%202024.pdf"),
    ("bpk_237092_perwalkot_10_2018.pdf", "?", "https://peraturan.bpk.go.id/Download/237092/Perwalkot%2010%202018%20wis.pdf"),
    ("bpk_380141_banjar_perwali_16_2025.pdf", "Banjar", "https://peraturan.bpk.go.id/Download/380141/Perwali%20Kota%20Banjar%20Nomor%2016%20Tahun%202025.pdf"),
    ("bpk_357064_2024pd3222001.pdf", "?", "https://peraturan.bpk.go.id/Download/357064/2024pd3222001.pdf"),
    ("balikpapan_jdih_874.pdf", "Balikpapan", "https://jdih.balikpapan.go.id/dokumen/download/874"),
    ("padang_perwako_2024_1.pdf", "Padang", "https://bapenda.padang.go.id/wp-content/uploads/peraturan/perwako_2024_1.pdf"),
    ("jambi_perwal_28_2024.pdf", "Jambi", "https://bpprd.jambikota.go.id/file/download/perwal_28_tahun_2024_1753724414.pdf"),
]
OUT.mkdir(parents=True, exist_ok=True)
man = OUT / "manifest.csv"
known = {r["file"]: r for r in csv.DictReader(man.open(encoding="utf-8"))} if man.exists() else {}
S = requests.Session(); S.headers["User-Agent"] = "hargawajar-research/0.1"
blocked = set()
for fn, city, url in SRC:
    host = urlparse(url).netloc
    p = OUT / fn
    if fn in known and known[fn]["status"] == "ok" and p.exists() and p.stat().st_size == int(known[fn]["bytes"]):
        continue
    if host in blocked:
        known[fn] = dict(file=fn, city=city, url=url, status="skipped-host-blocked", bytes=0); continue
    time.sleep(1.5)
    try:
        r = S.get(url, timeout=180, stream=True)
        if r.status_code in (403, 429):
            blocked.add(host)
        if r.status_code != 200:
            known[fn] = dict(file=fn, city=city, url=url, status=f"HTTP {r.status_code}", bytes=0)
            print(fn, r.status_code); continue
        tmp = p.with_suffix(".pdf.part")
        with tmp.open("wb") as f:
            for ch in r.iter_content(1 << 16):
                f.write(ch)
        head = tmp.open("rb").read(5)
        if head != b"%PDF-":
            tmp.unlink(); known[fn] = dict(file=fn, city=city, url=url, status="not-a-pdf", bytes=0)
            print(fn, "not a pdf"); continue
        tmp.replace(p)
        known[fn] = dict(file=fn, city=city, url=url, status="ok", bytes=p.stat().st_size)
        print(fn, p.stat().st_size, flush=True)
    except Exception as e:
        known[fn] = dict(file=fn, city=city, url=url, status=f"error {type(e).__name__}", bytes=0)
        print(fn, "error", e)
    with man.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["file", "city", "url", "status", "bytes"]); w.writeheader(); w.writerows(known.values())
with man.open("w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, ["file", "city", "url", "status", "bytes"]); w.writeheader(); w.writerows(known.values())
