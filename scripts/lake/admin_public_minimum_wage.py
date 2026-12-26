"""admin_public / minimum_wage -- Indonesian minimum wages 2026 (one per province, plus cities and regencies that set their own).

Run:  python scripts/lake/admin_public_minimum_wage.py
      (add --no-download to rebuild the CSVs from the pages already saved in raw\\)

What it does
1. Downloads every source page into data\\lake\\admin_public\\minimum_wage\\raw\\ (skips files that already
   exist, writes .part then renames, >= 1.1 s between requests per host, UA hargawajar-research/0.1,
   stops on a host after 403/429).
2. Rebuilds minimum_wage_2026_full.csv (and minimum_wage_history.csv) by PARSING the saved pages.  No value is typed
   in by hand: the FALLBACK table at the bottom of the source registry is empty on purpose.

Rules applied to values
- A wage is only emitted if the number is literally present in a saved source page.
- Sources quote either whole rupiah or rupiah with 2 decimals (e.g. Rp5.469.922,59), and news
  sites truncate or round those decimals.  wage_idr is the value rounded half-up to whole rupiah;
  two sources are treated as AGREEING when they differ by <= 1 rupiah (pure rounding/truncation).
- If sources differ by more than 1 rupiah for the same region, one row per distinct value is kept
  and conflict=1 is set on all of them (rows of one region are ordered most-corroborated value
  first).  Otherwise one row with conflict=0.  source_url is the best-priority source of that value.
- Priority of sources: 1 official documents (Permenaker 16/2026 annex, Kepgub PDF, pemprov
  sites), 2 detik.com, 3 databoks, 4 goodstats, 5 industry.co.id.
- Outputs: minimum_wage_2026_full.csv, minimum_wage_2026_no_city_wage.csv (cities and regencies without their own wage, for the 514
  accounting), minimum_wage_history.csv (UMP 2012-2025 from databoks/BPS + whatever 2025 UMK the pages print).
- goodstats lists every city and regency of a province, giving the provincial UMP for those without their
  own UMK.  A row whose value is within 1 rupiah of that province's UMP is therefore NOT emitted as
  a UMK row; it goes to minimum_wage_2026_no_city_wage.csv ("UMP applies") instead.

PDF text extraction needs `pypdf` (pip install pypdf into the venv; pure python).
"""
from __future__ import annotations

import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).parent))
from admin_public_common import LAKE, download  # noqa: E402

OUT = LAKE / "minimum_wage"
RAW = OUT / "raw"
REF = Path(__file__).resolve().parents[2] / "src/hargawajar/reference/minimum_wage_2026.csv"  # read-only cross-check

PROVINCES = [
    "Aceh", "Sumatera Utara", "Sumatera Barat", "Riau", "Jambi", "Sumatera Selatan", "Bengkulu",
    "Lampung", "Kepulauan Bangka Belitung", "Kepulauan Riau", "DKI Jakarta", "Jawa Barat",
    "Jawa Tengah", "DI Yogyakarta", "Jawa Timur", "Banten", "Bali", "Nusa Tenggara Barat",
    "Nusa Tenggara Timur", "Kalimantan Barat", "Kalimantan Tengah", "Kalimantan Selatan",
    "Kalimantan Timur", "Kalimantan Utara", "Sulawesi Utara", "Sulawesi Tengah", "Sulawesi Selatan",
    "Sulawesi Tenggara", "Gorontalo", "Sulawesi Barat", "Maluku", "Maluku Utara", "Papua Barat",
    "Papua", "Papua Tengah", "Papua Pegunungan", "Papua Selatan", "Papua Barat Daya",
]

GS = "https://data.goodstats.id/statistic/"
DB = "https://databoks.katadata.co.id/ketenagakerjaan/statistik/"
DT = "https://www.detik.com/"

# (key, parser, province-or-None, url)
SOURCES: list[tuple[str, str, str | None, str]] = [
    # ---- official documents -------------------------------------------------------------
    ("permenaker16_2026.pdf", "permenaker", None,
     "https://peraturan.go.id/files/permenaker-no-16-tahun-2026.pdf"),
    ("kepgub_banten_703_2025.pdf", "kepgub_banten", "Banten",
     "https://ppid.bantenprov.go.id/storage/document/kepgub-banten-upah-minimum-kabupaten-dan-kota-tahun-2026-202512241557.pdf"),
    ("disnaker_denpasar_umk2026.pdf", "denpasar", "Bali",
     "https://bursakerja.denpasarkota.go.id/files/image/UMK%202026.pdf"),
    ("jatengprov_182990.html", "jatengprov", "Jawa Tengah", "https://jatengprov.go.id/?p=182990"),
    # ---- national lists -----------------------------------------------------------------
    ("detik_ump38.html", "detik_ump", None,
     "https://finance.detik.com/berita-ekonomi-bisnis/d-8295123/daftar-lengkap-ump-di-38-provinsi-yang-langsung-berlaku-januari-2026"),
    ("databoks_ump_2012_2026.html", "databoks_ump", None,
     "https://databoks.katadata.co.id/ketenagakerjaan/multiple/799de544cf39e00/upah-minimum-provinsi-ump-menurut-provinsi"),
    ("industry_152368.html", "industry", None,
     "https://www.industry.co.id/read/152368/daftar-gaji-umr-umk-2026-di-seluruh-indonesia-lengkap-38-provinsi"),
    # ---- detik.com per province -----------------------------------------------------------
    ("detik_jabar.html", "detik_list", "Jawa Barat",
     DT + "jabar/bisnis/d-8276785/daftar-lengkap-besaran-ump-umk-jabar-2026"),
    ("detik_jateng.html", "detik_list", "Jawa Tengah",
     DT + "jateng/bisnis/d-8275954/daftar-lengkap-umk-2026-se-jateng-semarang-tertinggi-banjarnegara-terendah"),
    ("detik_jatim.html", "detik_list", "Jawa Timur",
     DT + "jatim/bisnis/d-8277107/resmi-ini-besaran-umk-2026-se-jawa-timur"),
    ("detik_diy.html", "detik_diy", "DI Yogyakarta", DT + "jogja/bisnis/d-8275395/daftar-umk-se-diy-2026"),
    ("detik_sumut.html", "detik_sumut", "Sumatera Utara",
     DT + "sumut/berita/d-8278149/daftar-umk-tahun-2026-33-kabupaten-kota-di-sumut-segini-besarannya"),
    ("detik_ntb.html", "detik_ntb", "Nusa Tenggara Barat",
     DT + "bali/nusra/d-8287566/daftar-umk-di-seluruh-kabupaten-ntb-berlaku-1-januari-sumbawa-barat-tertinggi"),
    ("detik_jambi.html", "detik_jambi", "Jambi",
     DT + "sumbagsel/berita/d-8275869/ump-dan-umk-2026-di-provinsi-jambi-diumumkan-ini-besarannya"),
    # ---- databoks (katadata) per province -------------------------------------------------
    ("databoks_diy.html", "databoks", "DI Yogyakarta",
     DB + "6951f5ebd84f2/besaran-umk-diy-pada-2026-kota-yogyakarta-tertinggi"),
    ("databoks_jabar.html", "databoks", "Jawa Barat",
     DB + "6952000cb2b3e/daftar-umk-2026-di-jawa-barat-kota-bekasi-tertinggi"),
    ("databoks_jateng.html", "databoks", "Jawa Tengah",
     DB + "695241ef33125/daftar-umk-2026-di-jawa-tengah-kota-semarang-terbesar"),
    ("databoks_ntb.html", "databoks", "Nusa Tenggara Barat",
     DB + "695335aaeb20e/besaran-umk-2026-di-ntb-sumbawa-barat-tertinggi"),
    ("databoks_kalbar.html", "databoks", "Kalimantan Barat",
     DB + "695363a5dc9b2/daftar-umk-2026-di-kalimantan-barat-ketapang-tertinggi"),
    ("databoks_kalteng.html", "databoks", "Kalimantan Tengah",
     DB + "69548df052fc8/besaran-umk-2026-di-kalimantan-tengah-barito-utara-tertinggi"),
    # ---- goodstats per province (37 provinces; DKI Jakarta has no UMK) --------------------
    ("goodstats_aceh.html", "goodstats", "Aceh", GS + "daftar-umk-aceh-2026-kota-banda-aceh-naik-6-k5blv"),
    ("goodstats_sumut.html", "goodstats", "Sumatera Utara", GS + "daftar-umk-sumatra-utara-2026-kota-medan-naik-8-RCShe"),
    ("goodstats_sumbar.html", "goodstats", "Sumatera Barat", GS + "daftar-umk-sumatra-barat-2026-semua-daerah-gunakan-ump-98PB7"),
    ("goodstats_riau.html", "goodstats", "Riau", GS + "daftar-umk-riau-2026-kota-dumai-jadi-yang-tertinggi-bDVe3"),
    ("goodstats_jambi.html", "goodstats", "Jambi", GS + "simak-daftar-umk-jambi-2026-Mrta2"),
    ("goodstats_sumsel.html", "goodstats", "Sumatera Selatan", GS + "simak-daftar-umk-sumatra-selatan-2026-HxIvG"),
    ("goodstats_bengkulu.html", "goodstats", "Bengkulu", GS + "simak-daftar-umk-bengkulu-2026-9mylj"),
    ("goodstats_lampung.html", "goodstats", "Lampung", GS + "simak-daftar-umk-lampung-2026-Tce34"),
    ("goodstats_babel.html", "goodstats", "Kepulauan Bangka Belitung", GS + "simak-daftar-umk-bangka-belitung-2026-NIqBD"),
    ("goodstats_kepri.html", "goodstats", "Kepulauan Riau", GS + "daftar-umk-kepulauan-riau-2026-kota-batam-naik-7-5FDJ8"),
    ("goodstats_jabar.html", "goodstats", "Jawa Barat", GS + "simak-daftar-umk-jawa-barat-2026-xGgha"),
    ("goodstats_jateng.html", "goodstats", "Jawa Tengah", GS + "daftar-umk-jawa-tengah-2026-kota-semarang-naik-7-8b5Hw"),
    ("goodstats_diy.html", "goodstats", "DI Yogyakarta", GS + "simak-daftar-umk-di-yogyakarta-2026-chqOw"),
    ("goodstats_jatim.html", "goodstats", "Jawa Timur", GS + "simak-daftar-umk-jawa-timur-2026-zX7B4"),
    ("goodstats_banten.html", "goodstats", "Banten", GS + "daftar-umk-banten-2026-kota-cilegon-jadi-yang-tertinggi-VkBee"),
    ("goodstats_bali.html", "goodstats", "Bali", GS + "daftar-umk-bali-2026-kab-badung-paling-tinggi-LPzs0"),
    ("goodstats_ntb.html", "goodstats", "Nusa Tenggara Barat", GS + "simak-besaran-umk-provinsi-nusa-tenggara-barat-2026-u5Lp9"),
    ("goodstats_ntt.html", "goodstats", "Nusa Tenggara Timur", GS + "daftar-umk-ntt-2026-kota-kupang-naik-5-SOOBh"),
    ("goodstats_kalbar.html", "goodstats", "Kalimantan Barat", GS + "simak-besaran-umk-provinsi-kalimantan-barat-2026-QkFFM"),
    ("goodstats_kalteng.html", "goodstats", "Kalimantan Tengah", GS + "simak-besaran-umk-provinsi-kalimantan-tengah-2026-5BtCb"),
    ("goodstats_kalsel.html", "goodstats", "Kalimantan Selatan", GS + "simak-besaran-umk-provinsi-kalimantan-selatan-2026-TrPK0"),
    ("goodstats_kaltim.html", "goodstats", "Kalimantan Timur", GS + "umk-kalimantan-timur-2026-kabupaten-berau-tertinggi-capai-rp439-juta-FHF02"),
    ("goodstats_kaltara.html", "goodstats", "Kalimantan Utara", GS + "umk-kalimantan-utara-2026-kota-tarakan-tembus-rp474-juta-XEoGg"),
    ("goodstats_sulut.html", "goodstats", "Sulawesi Utara", GS + "daftar-umk-sulawesi-utara-2026-kota-manado-paling-tinggi-qIW5v"),
    ("goodstats_sulteng.html", "goodstats", "Sulawesi Tengah", GS + "simak-daftar-umk-sulawesi-tengah-2026-fZf3E"),
    ("goodstats_sulsel.html", "goodstats", "Sulawesi Selatan", GS + "daftar-umk-sulawesi-selatan-2026-kota-makassar-naik-6-l7raV"),
    ("goodstats_sultra.html", "goodstats", "Sulawesi Tenggara", GS + "simak-daftar-umk-sulawesi-tenggara-2026-wylV1"),
    ("goodstats_gorontalo.html", "goodstats", "Gorontalo", GS + "daftar-umk-gorontalo-2026-semua-daerah-gunakan-ump-uNVQv"),
    ("goodstats_sulbar.html", "goodstats", "Sulawesi Barat", GS + "daftar-umk-sulawesi-barat-2026-kab-pasangkayu-paling-tinggi-dmlCM"),
    ("goodstats_maluku.html", "goodstats", "Maluku", GS + "daftar-umk-maluku-2026-kota-ambon-naik-6-AYiqG"),
    ("goodstats_malut.html", "goodstats", "Maluku Utara", GS + "daftar-umk-maluku-utara-2026-kota-ternate-naik-4-mpt1o"),
    ("goodstats_papuabarat.html", "goodstats", "Papua Barat", GS + "daftar-umk-papua-barat-2026-naik-6-SMqyT"),
    ("goodstats_papua.html", "goodstats", "Papua", GS + "simak-daftar-umk-papua-2026-pa9a4"),
    ("goodstats_papuatengah.html", "goodstats", "Papua Tengah", GS + "simak-daftar-umk-papua-tengah-2026-FNgL2"),
    ("goodstats_papuapegunungan.html", "goodstats", "Papua Pegunungan", GS + "daftar-umk-papua-pegunungan-2026-naik-5-u1brP"),
    ("goodstats_papuaselatan.html", "goodstats", "Papua Selatan", GS + "simak-daftar-umk-papua-selatan-2026-AdkUV"),
    ("goodstats_papuabaratdaya.html", "goodstats", "Papua Barat Daya", GS + "simak-daftar-umk-papua-barat-daya-2026-QzQHs"),
]



# 2025 pages used only for minimum_wage_history.csv (secondary product)
HIST_SOURCES: list[tuple[str, str, str | None, str]] = [
    ("hist2025_goodstats_aceh.html", "goodstats", "Aceh", GS + "daftar-umk-aceh-2025-lVCi3"),
    ("hist2025_goodstats_sumut.html", "goodstats", "Sumatera Utara", GS + "simak-besaran-umk-sumatra-utara-2025-9n3EE"),
    ("hist2025_goodstats_bengkulu.html", "goodstats", "Bengkulu", GS + "simak-besaran-umk-bengkulu-2025-xe0vL"),
    ("hist2025_goodstats_babel.html", "goodstats", "Kepulauan Bangka Belitung", GS + "daftar-umk-bangka-belitung-2025-5fmy3"),
    ("hist2025_goodstats_kepri.html", "goodstats", "Kepulauan Riau", GS + "daftar-umk-kepulauan-riau-2025-hMBwK"),
    ("hist2025_goodstats_jateng.html", "goodstats", "Jawa Tengah", GS + "daftar-umk-jawa-tengah-2025-qIjg6"),
    ("hist2025_goodstats_diy.html", "goodstats", "DI Yogyakarta", GS + "simak-besaran-umk-di-yogyakarta-2025-zy7sN"),
    ("hist2025_goodstats_banten.html", "goodstats", "Banten", GS + "daftar-umk-banten-2025-jWd6h"),
    ("hist2025_goodstats_bali.html", "goodstats", "Bali", GS + "daftar-umk-bali-2025-omecs"),
    ("hist2025_goodstats_ntt.html", "goodstats", "Nusa Tenggara Timur", GS + "simak-besaran-umk-nusa-tenggara-timur-2025-hREQw"),
    ("hist2025_goodstats_kalbar.html", "goodstats", "Kalimantan Barat", GS + "simak-besaran-umk-kalimantan-barat-2025-U6Sav"),
    ("hist2025_goodstats_kalteng.html", "goodstats", "Kalimantan Tengah", GS + "simak-besaran-umk-kalimantan-tengah-2025-Mqw4L"),
    ("hist2025_goodstats_kalsel.html", "goodstats", "Kalimantan Selatan", GS + "daftar-umk-kalimantan-selatan-2025-7yrp2"),
    ("hist2025_goodstats_sulut.html", "goodstats", "Sulawesi Utara", GS + "daftar-umk-sulawesi-utara-2025-vICQW"),
    ("hist2025_goodstats_sultra.html", "goodstats", "Sulawesi Tenggara", GS + "simak-besaran-umk-sulawesi-tenggara-2025-dak77"),
    ("hist2025_goodstats_gorontalo.html", "goodstats", "Gorontalo", GS + "daftar-umk-gorontalo-2025-7SQHO"),
    ("hist2025_goodstats_sulbar.html", "goodstats", "Sulawesi Barat", GS + "simak-besaran-umk-sulawesi-barat-2025-A4xNv"),
    ("hist2025_goodstats_maluku.html", "goodstats", "Maluku", GS + "simak-besaran-umk-maluku-2025-NbYfa"),
    ("hist2025_goodstats_malut.html", "goodstats", "Maluku Utara", GS + "daftar-umk-maluku-utara-2025-ysVJp"),
]

# Hand-transcribed fallback rows (level, province, name, wage_idr, source_url).
# EMPTY ON PURPOSE: every value in the output is machine-parsed from a page saved in raw\.
FALLBACK: list[tuple[str, str, str, int, str]] = []

PRIORITY = {"permenaker": 1, "kepgub_banten": 1, "denpasar": 1, "jatengprov": 1,
            "detik_list": 2, "detik_diy": 2, "detik_sumut": 2, "detik_ntb": 2, "detik_jambi": 2,
            "detik_ump": 2, "databoks": 3, "databoks_ump": 3, "goodstats": 4, "industry": 5, "fallback": 9}

NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?"
RP = r"Rp\.?\s*\.?\s*(" + NUM + r")"

PROV_ALIAS = {
    "daerah khusus ibu kota jakarta": "DKI Jakarta", "dki jakarta": "DKI Jakarta", "jakarta": "DKI Jakarta",
    "daerah istimewa yogyakarta": "DI Yogyakarta", "di yogyakarta": "DI Yogyakarta",
    "d.i yogyakarta": "DI Yogyakarta", "d.i. yogyakarta": "DI Yogyakarta",
    "bangka belitung": "Kepulauan Bangka Belitung", "kep, bangka belitung": "Kepulauan Bangka Belitung",
    "kep, riau": "Kepulauan Riau",
}
for _p in PROVINCES:
    PROV_ALIAS[_p.lower()] = _p
    PROV_ALIAS[_p.lower().replace("sumatera", "sumatra")] = _p
BARE_ALIAS = {"jogja": "yogyakarta", "tobasamosir": "toba", "pangkep": "pangkajenedankepulauan"}
# spelling used in the output when sources spell a name differently (official Kemendagri spelling)
DISPLAY_BARE = {"yogyakarta": "Yogyakarta", "labuhanbatu": "Labuhanbatu",
                "labuhanbatuselatan": "Labuhanbatu Selatan", "labuhanbatuutara": "Labuhanbatu Utara",
                "batanghari": "Batanghari"}


def idr(s: str) -> float:
    """'5.469.922,59' -> 5469922.59 (Indonesian thousands dot / decimal comma)."""
    whole, _, dec = s.partition(",")
    return float(whole.replace(".", "") + ("." + dec if dec else ""))


def rnd(v: float) -> int:
    return int(v + 0.5)


def prov_of(s: str) -> str | None:
    return PROV_ALIAS.get(re.sub(r"\s+", " ", s).strip().lower())


def split_name(raw: str) -> tuple[str | None, str]:
    """'Kab. Tanjung Jabung Barat (Tanjabbar)' -> ('kab', 'Tanjung Jabung Barat')."""
    s = re.sub(r"\([^)]*\)", " ", raw)
    s = re.sub(r"\s+", " ", s).strip(" .,:;-")
    m = re.match(r"^(Kabupaten|Kab\.?|Kota)\s+(.+)$", s, re.I)
    if not m:
        return None, s
    kind = "kota" if m.group(1).lower() == "kota" else "kab"
    return kind, m.group(2).strip()


def bare_key(bare: str) -> str:
    k = re.sub(r"[^a-z]", "", bare.lower())
    return BARE_ALIAS.get(k, k)


def html_lines(path: Path) -> list[str]:
    soup = BeautifulSoup(path.read_bytes(), "lxml")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return [re.sub(r"\s+", " ", x).strip() for x in soup.get_text("\n").split("\n") if x.strip()]


def pdf_lines(path: Path) -> list[str]:
    import pypdf
    out: list[str] = []
    for page in pypdf.PdfReader(str(path)).pages:
        out += [re.sub(r"\s+", " ", x).strip() for x in (page.extract_text() or "").split("\n")]
    return [x for x in out if x]


def ob(year, level, prov, name, value, parser, url):
    return {"year": year, "level": level, "province": prov, "name": name, "value": value,
            "parser": parser, "url": url}


# ------------------------------------------------------------------------------- parsers
def p_goodstats(path, prov, url, parser="goodstats", year=2026):
    """goodstats / databoks: one line per region, 'Kab. X: Rp1.234.567'."""
    lines, rows = html_lines(path), []
    for i, ln in enumerate(lines):
        m = re.match(r"^(?:\d+\.\s*)?(.{2,60}?)\s*:\s*Rp\s?(" + NUM + r")\.?$", ln)
        if m:
            rows.append(ob(year, "city", prov, m.group(1), idr(m.group(2)), parser, url))
            continue
        m = re.match(r"^:\s*Rp\s?(" + NUM + r")\.?$", ln)      # name is a link on the previous line
        if m and i and re.match(r"^(Kota|Kab\.?|Kabupaten)\s+[A-Za-z .\-]{2,50}$", lines[i - 1]):
            rows.append(ob(year, "city", prov, lines[i - 1], idr(m.group(1)), parser, url))
    return rows


def p_databoks(path, prov, url):
    return p_goodstats(path, prov, url, parser="databoks")


def p_detik_list(path, prov, url):
    """detik Jabar/Jateng/Jatim: '12. Kab. X Rp 1.234.567,00'."""
    rows = []
    for ln in html_lines(path):
        m = re.match(r"^(?:\d+\.\s*)?((?:Kota|Kab\.|Kabupaten)\s+.+?)\s+Rp\s?(" + NUM + r")[.S]*$", ln)
        if m:
            rows.append(ob(2026, "city", prov, m.group(1), idr(m.group(2)), "detik_list", url))
    return rows


def p_detik_diy(path, prov, url):
    """Three-line blocks: name / 'Kenaikan x persen' / 'UMK Rp n'."""
    lines, rows = html_lines(path), []
    for i, ln in enumerate(lines):
        m = re.match(r"^UMK Rp\s?(" + NUM + r")$", ln)
        if m and i >= 2 and re.match(r"^(Kota|Kabupaten)\s", lines[i - 2]):
            rows.append(ob(2026, "city", prov, lines[i - 2], idr(m.group(1)), "detik_diy", url))
    return rows


def p_detik_sumut(path, prov, url):
    """'1. Kabupaten X' then bullet lines 'UMK 2025: Rp a' and 'UMK 2026: Rp b'."""
    rows, cur = [], None
    for ln in html_lines(path):
        h = re.match(r"^\d+\.\s+((?:Kabupaten|Kota)\s+.+)$", ln)
        if h:
            cur = h.group(1)
            continue
        m = re.match(r"^\W*UMK (2025|2026):\s*Rp\s?(" + NUM + r")\s*$", ln)
        if m and cur:
            rows.append(ob(int(m.group(1)), "city", prov, cur, idr(m.group(2)), "detik_sumut", url))
    return rows


def p_detik_ntb(path, prov, url):
    """'1. Kabupaten X: dari Rp a menjadi Rp b' (a = 2025, b = 2026)."""
    rows = []
    for ln in html_lines(path):
        m = re.match(r"^\d+\.\s+((?:Kabupaten|Kota)\s+.+?):\s*dari\s+(?:Rp\s?)?(" + NUM + r")\s+menjadi\s+Rp\s?("
                     + NUM + r")$", ln)
        if m:
            rows.append(ob(2025, "city", prov, m.group(1), idr(m.group(2)), "detik_ntb", url))
            rows.append(ob(2026, "city", prov, m.group(1), idr(m.group(3)), "detik_ntb", url))
    return rows


def p_detik_jambi(path, prov, url):
    """'1. Kabupaten X' then a line starting 'UMK <x> Tahun 2026 [=] Rp n' (sector lines ignored)."""
    rows, cur, on = [], None, False
    for ln in html_lines(path):
        if ln.startswith("Berikut Upah Minimum Kab/Kota"):
            on = True
            continue
        if not on:
            continue
        h = re.match(r"^\d+\.\s+((?:Kabupaten|Kota)\s+.+)$", ln)
        if h:
            cur = h.group(1)
            continue
        m = re.match(r"^[-\s]*UMK\s.{0,40}?Tahun 2026\s*=?\s*" + RP, ln)
        if m and cur:
            rows.append(ob(2026, "city", prov, cur, idr(m.group(1)), "detik_jambi", url))
            cur = None
    return rows


def p_detik_ump(path, prov, url):
    """'16. Banten: Rp 3.100.881,40' x 38."""
    rows = []
    for ln in html_lines(path):
        m = re.match(r"^\d+\.\s+(.+?):\s*Rp\s?(" + NUM + r")$", ln)
        if m and prov_of(m.group(1)):
            p = prov_of(m.group(1))
            rows.append(ob(2026, "province", p, p, idr(m.group(2)), "detik_ump", url))
    return rows


def p_databoks_ump(path, prov, url):
    """databoks 'Upah Minimum Provinsi Periode 2013-2026' (source quoted on the page: BPS).  The chart
    data is embedded as JSON objects {"name": province, ..., "value": v, "year": "YYYY-12-31"}."""
    text = path.read_text(encoding="utf-8", errors="replace")
    pat = re.compile(r'{"name":"([^"]+)","id":D+,"fill":"[^"]*","system_id":D+,"value":([D.]+),"year":"(D{4})-12-31"}'
                     .replace("D", r"\d"))
    seen, rows = set(), []
    for name, val, year in pat.findall(text):
        p = prov_of(name)
        if p and (p, year, val) not in seen:
            seen.add((p, year, val))
            rows.append(ob(int(year), "province", p, p, float(val), "databoks_ump", url))
    return rows


def p_industry(path, prov, url):
    """Province line followed by '— Rp a (naik x% dari Rp b)'; kab line followed by '(Prov) — Rp a'."""
    lines, rows = html_lines(path), []
    for i, ln in enumerate(lines[1:], 1):
        m = re.match(r"^— Rp(" + NUM + r") \((?:naik [\d,]+% dari Rp(" + NUM + r")|.*)\)$", ln)
        if m and prov_of(lines[i - 1]):
            p = prov_of(lines[i - 1])
            rows.append(ob(2026, "province", p, p, idr(m.group(1)), "industry", url))
            if m.group(2):
                rows.append(ob(2025, "province", p, p, idr(m.group(2)), "industry", url))
        m = re.match(r"^\((.+?)\) — Rp(" + NUM + r")$", ln)
        if m and prov_of(m.group(1)) and re.match(r"^(Kota|Kabupaten)\s", lines[i - 1]):
            rows.append(ob(2026, "city", prov_of(m.group(1)), lines[i - 1], idr(m.group(2)), "industry", url))
    return rows


def p_jatengprov(path, prov, url):
    """Official pemprov table: No | Kabupaten/Kota | UMK 2026 (Rp); last row is the UMP."""
    rows = []
    soup = BeautifulSoup(path.read_bytes(), "lxml")
    for tr in soup.find_all("tr"):
        cells = [re.sub(r"\s+", " ", td.get_text(" ")).strip() for td in tr.find_all(["td", "th"])]
        vals = [c for c in cells if re.fullmatch(NUM, c)]
        names = [c for c in cells if re.match(r"^(Kab\.|Kabupaten|Kota)\s", c)]
        if len(vals) == 1 and len(names) == 1:
            rows.append(ob(2026, "city", prov, names[0], idr(vals[0]), "jatengprov", url))
        elif len(vals) == 1 and any(re.search(r"\bUMP\b|Provinsi", c) for c in cells):
            rows.append(ob(2026, "province", prov, prov, idr(vals[0]), "jatengprov", url))
    return rows


def p_kepgub_banten(path, prov, url):
    """Lampiran Kepgub Banten 703/2025: '1. Kabupaten X Rp<2026> Rp<2025> 4,79%'."""
    rows = []
    for ln in pdf_lines(path):
        m = re.match(r"^\d+\.\s+((?:Kabupaten|Kota)\s+.+?)\s+Rp(" + NUM + r")\s+Rp(" + NUM + r")\s+[\d,]+%$", ln)
        if m:
            rows.append(ob(2026, "city", prov, m.group(1), idr(m.group(2)), "kepgub_banten", url))
            rows.append(ob(2025, "city", prov, m.group(1), idr(m.group(3)), "kepgub_banten", url))
    return rows


def p_denpasar(path, prov, url):
    """Disnaker Denpasar announcement of Kepgub Bali 1021/03-M/HK/2025: '1. Badung 3.791.002,57'."""
    rows, on = [], False
    for ln in pdf_lines(path):
        if "(UMK) Tahun 2026, sebagai berikut" in ln:
            on = True
        elif "(UMSK) Tahun 2026, sebagai berikut" in ln:
            on = False
        m = re.match(r"^\d+\.\s+([A-Za-z ]+?)\s+(" + NUM + r")$", ln)
        if on and m:
            rows.append(ob(2026, "city", prov, m.group(1), idr(m.group(2)), "denpasar", url))
    return rows


def p_permenaker(path, prov, url):
    """Annex of Permenaker 16/2026: city/regency whose 2026 minimum wage exceeds Rp3,500,000.

    * UMK row  = a city/regency entry carrying exactly two amounts: the UMK and the same value rounded
      up to the next Rp100,000 (column 5 of the annex).
    * Entries inside a merged 'Tidak ditetapkan UMK, sehingga menggunakan UMP ...' cell carry zero
      or one amount; they are returned with level='noumk' (no value) for minimum_wage_2026_no_city_wage.csv.
    * A UMP quoted in such a merged cell is emitted as a province row only when the extracted text
      keeps it intact, i.e. '... sebagai acuan sebesar Rp<ump> Rp<ump rounded up to 100,000>'.
    """
    lines = pdf_lines(path)
    lines = lines[next(i for i, x in enumerate(lines) if x.startswith("LAMPIRAN")):]
    lines = lines[:next(i for i, x in enumerate(lines) if x.startswith("MENTERI KETENAGAKERJAAN"))]
    merged, i = [], 0
    while i < len(lines):                      # re-join province names wrapped over two lines
        m = re.match(r"^(\d+)\s+([A-Za-z ]+)$", lines[i])
        if m and i + 2 < len(lines) and prov_of(m.group(2) + " " + lines[i + 1]):
            merged.append(f"{m.group(1)} {m.group(2)} {lines[i + 1]} {lines[i + 2]}")
            i += 3
        else:
            merged.append(lines[i])
            i += 1
    lines = merged
    prov_re = "|".join(sorted((re.escape(k).replace(r"\ ", r"\s+") for k in PROV_ALIAS), key=len, reverse=True))
    two = re.compile(r"Rp(" + NUM + r")\s+Rp(" + NUM + r")$")
    stop = r"(?:Tidak\b|sehingga\b|UMP\b|sebagai\b|Rp)"
    rows, cur_prov, pend = [], None, None      # pend = [province, name] of an entry awaiting its amounts

    def flush_noumk():
        nonlocal pend
        if pend:
            rows.append(ob(2026, "noumk", pend[0], pend[1].replace(" Administrasi ", " "), None, "permenaker", url))
        pend = None

    for ln in lines:
        m = re.match(r"^(?:\d+\s+)?(" + prov_re + r")\s+\d+\s+(?=Kabupaten|Kota)", ln, re.I)
        if m:
            flush_noumk()
            cur_prov = prov_of(m.group(1))
            ln = ln[m.end():]
        else:
            ln = re.sub(r"^\d+\s+(?=(?:Kabupaten|Kota)\s)", "", ln)
        amounts = two.search(ln)
        head = re.match(r"^((?:Kabupaten|Kota)\s+[A-Za-z .\-]+?)(?:\s+" + stop + r".*)?$", ln)
        if head:
            flush_noumk()
            if amounts:
                name = head.group(1)
            else:
                pend = [cur_prov, head.group(1), 0]
                continue
        elif pend and amounts and ln.startswith("Rp"):
            name, pend = pend[1], None         # amounts on their own line after a wrapped name
        elif pend and not pend[2] and re.fullmatch(r"[A-Z][a-z]+(?: [A-Z][a-z]+)?", ln):
            pend[1] += " " + ln                # second line of a wrapped name ('Utara', 'Ilir', ...)
            pend[2] = 1
            continue
        else:
            continue
        umk, up = idr(amounts.group(1)), idr(amounts.group(2))
        if cur_prov and up % 100000 == 0 and 0 <= up - umk < 100000:
            rows.append(ob(2026, "city", cur_prov, name, umk, "permenaker", url))
    flush_noumk()
    text = " ".join(lines)
    for m in re.finditer(r"UMP\s+((?:[A-Z][a-z]+\s+){1,6}?)sebagai\s+acuan\s+sebesar\s+Rp(" + NUM + r")\s+Rp("
                         + NUM + r")", text):
        p, v, up = prov_of(m.group(1)), idr(m.group(2)), idr(m.group(3))
        if p and up % 100000 == 0 and 0 <= up - v < 100000:
            rows.append(ob(2026, "province", p, p, v, "permenaker", url))
    return rows


PARSERS = {k[2:]: v for k, v in list(globals().items()) if k.startswith("p_")}


# --------------------------------------------------------------------------------- build
def fetch_sources(sources) -> dict[str, str]:
    """Download all sources; returns {key: status}. Stops using a host after 403/429."""
    from urllib.parse import urlparse
    RAW.mkdir(parents=True, exist_ok=True)
    blocked: set[str] = set()
    status = {}
    for key, _parser, _prov, url in sources:
        host = urlparse(url).netloc
        dest = RAW / key
        if host in blocked and not dest.exists():
            status[key] = "skipped (host blocked)"
            continue
        st = download(url, dest, min_size=2000)
        if st.startswith("BLOCKED"):
            blocked.add(host)
        status[key] = st
        size = dest.stat().st_size if dest.exists() else 0
        print(f"{st:12s} {size:>10,d}  raw/{key}  <- {url}", flush=True)
    return status


def parse_all(sources, year_override=None) -> list[dict]:
    obs = []
    for key, parser, prov, url in sources:
        path = RAW / key
        if not path.exists():
            print(f"  MISSING raw/{key} -- not parsed")
            continue
        rows = PARSERS[parser](path, prov, url)
        if year_override:
            for r in rows:
                r["year"] = year_override
        for r in rows:
            r["file"] = key
        n26 = sum(r["year"] == 2026 for r in rows)
        print(f"  parsed {len(rows):3d} rows ({n26:3d} for 2026)  raw/{key}")
        obs += rows
    return obs


def resolve_names(obs: list[dict]) -> list[dict]:
    """Attach kind (city/regency) + bare key; bare names borrow the kind from other sources."""
    for r in obs:
        if r["level"] == "province":
            r["kind"], r["bare"], r["key"] = "prov", r["province"], r["province"]
        else:
            r["kind"], r["bare"] = split_name(r["name"])
            r["key"] = bare_key(r["bare"])
    kinds = defaultdict(set)
    for r in obs:
        if r["level"] != "province" and r["kind"]:
            kinds[(r["province"], r["key"])].add(r["kind"])
    out = []
    for r in obs:
        if r["level"] != "province" and r["kind"] is None:
            ks = kinds.get((r["province"], r["key"]), set())
            if len(ks) != 1:
                print(f"  DROPPED (city/regency ambiguous or unknown): {r['province']} / {r['name']} from {r['file']}")
                continue
            r["kind"] = next(iter(ks))
        out.append(r)
    return out


def display(r: dict) -> str:
    if r["level"] == "province":
        return r["province"]
    return ("Kota " if r["kind"] == "kota" else "Kabupaten ") + DISPLAY_BARE.get(r["key"], r["bare"])


def cluster(rows: list[dict]) -> list[list[dict]]:
    """Group observations of one region into clusters of values agreeing within 1 rupiah."""
    rows = sorted(rows, key=lambda r: (PRIORITY[r["parser"]], r["file"]))
    clusters: list[list[dict]] = []
    for r in rows:
        for c in clusters:
            if abs(rnd(r["value"]) - rnd(c[0]["value"])) <= 1:
                c.append(r)
                break
        else:
            clusters.append([r])
    return clusters


def pick(c: list[dict]) -> dict:
    """Representative of a cluster (members agree within 1 rupiah): the best-priority member that
    quotes decimals (rounded half-up); if none does, the best-priority member with the largest
    value (a 1-rupiah gap between whole numbers is truncation vs rounding of hidden decimals)."""
    dec = [r for r in c if r["value"] != int(r["value"])]
    if dec:
        return dec[0]
    top = max(rnd(r["value"]) for r in c)
    return next(r for r in c if rnd(r["value"]) == top)


def build() -> None:
    print("Parsing 2026 sources")
    obs = resolve_names(parse_all(SOURCES))
    for lvl, prov, name, wage, url in FALLBACK:
        obs += resolve_names([dict(ob(2026, lvl, prov, name, float(wage), "fallback", url), file="FALLBACK")])
    hist_obs = [r for r in obs if r["year"] != 2026]
    pdf_noumk = {(r["province"], r["kind"], r["key"]): r for r in obs if r["level"] == "noumk"}
    # provinces whose UMP exceeds Rp3.5 jt appear in the annex with ALL their city/regency
    pdf_provs = {r["province"] for r in obs if r["level"] == "noumk"}
    obs = [r for r in obs if r["year"] == 2026 and r["level"] != "noumk"]

    # ---- UMP ---------------------------------------------------------------------------
    by = defaultdict(list)
    for r in obs:
        by[(r["level"], r["province"], r["kind"], r["key"])].append(r)
    ump_vals = defaultdict(list)          # province -> all UMP values seen (rounded)
    for (lvl, prov, _k, _key), rows in by.items():
        if lvl == "province":
            ump_vals[prov] = [rnd(c[0]["value"]) for c in cluster(rows)]

    # ---- city/regency listed at the UMP value by goodstats/databoks => "UMP applies" ---------
    def at_ump(r):
        return any(abs(rnd(r["value"]) - u) <= 1 for u in ump_vals.get(r["province"], []))
    no_umk, kept, flags = {}, defaultdict(list), []
    for k, rows in by.items():
        if k[0] == "city":
            real = [r for r in rows if not (r["parser"] in ("goodstats", "databoks") and at_ump(r))]
            follow = [r for r in rows if r not in real]
            if real:
                kept[k] = real
                if follow:
                    print(f"  NOTE {k[1]} / {display(rows[0])}: {follow[0]['file']} lists it at the UMP "
                          f"but {real[0]['file']} gives UMK {rnd(real[0]['value'])}")
            elif follow:
                no_umk[k] = follow[0]
        else:
            kept[k] = rows

    out = []
    for k, rows in kept.items():
        cl = cluster(rows)
        for c in cl:
            best = pick(c)
            out.append({"level": best["level"], "province": best["province"], "name": display(best),
                        "wage_idr": rnd(best["value"]), "source_url": best["url"],
                        "conflict": int(len(cl) > 1),
                        "_n": len(c), "_files": ",".join(sorted({x["file"] for x in c}))})
    order = {p: i for i, p in enumerate(PROVINCES)}
    out.sort(key=lambda r: (r["level"] != "province", order[r["province"]], r["name"], -r["_n"]))

    # ---- sanity checks -------------------------------------------------------------------
    for r in out:
        if not 2_000_000 <= r["wage_idr"] <= 7_000_000:
            flags.append(f"OUT OF RANGE 2-7 jt: {r['province']} / {r['name']} = {r['wage_idr']}")
        if r["level"] == "city" and ump_vals.get(r["province"]) and r["wage_idr"] < min(ump_vals[r["province"]]) - 1:
            flags.append(f"UMK < UMP: {r['province']} / {r['name']} = {r['wage_idr']} (UMP {ump_vals[r['province']]})")
    missing = [p for p in PROVINCES if not ump_vals.get(p)]
    if missing:
        flags.append(f"NO UMP ROW for: {missing}")

    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["level", "province", "name", "wage_idr", "source_url", "conflict"]
    with open(OUT / "minimum_wage_2026_full.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    # union of the two "no own UMK" lists: goodstats rows at the UMP value + Permenaker merged cells
    have = {(k[1], k[2], k[3]) for k in kept if k[0] == "city"}
    nu = {}
    for k, r in no_umk.items():
        nu[(k[1], k[2], k[3])] = [r["province"], display(r), rnd(r["value"]), r["url"], "", ""]
    for k3, r in pdf_noumk.items():
        if k3 in have:
            flags.append(f"Permenaker says no UMK but another source gives one: {r['province']} / {display(r)}")
            continue
        if k3 in nu:
            nu[k3][4] = r["url"]
        else:
            nu[k3] = [r["province"], display(r), "", "", r["url"], ""]
    for k3, row in nu.items():
        if row[0] in pdf_provs and not row[4]:
            row[5] = "listed by goodstats only; absent from the Permenaker 16/2026 annex list for this province"
    no_rows = sorted(nu.values(), key=lambda r: (order[r[0]], r[1]))
    with open(OUT / "minimum_wage_2026_no_city_wage.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["province", "name", "ump_value_listed_idr", "source_url_goodstats", "source_url_permenaker", "note"])
        w.writerows(no_rows)

    # ---- report --------------------------------------------------------------------------
    kk = [r for r in out if r["level"] == "city"]
    print(f"\nminimum_wage_2026_full.csv: {len(out)} rows = {sum(r['level'] == 'province' for r in out)} province rows "
          f"({len(ump_vals)} provinces) + {len(kk)} city/regency rows "
          f"({len({(r['province'], r['name']) for r in kk})} distinct city/regency)")
    print(f"minimum_wage_2026_no_city_wage.csv: {len(no_rows)} city/regency without their own UMK (UMP applies): "
          f"{len(no_umk)} listed by goodstats at the UMP value, {len(pdf_noumk)} in Permenaker merged cells")
    for r in no_rows:
        if r[5]:
            print(f"  CHECK no-UMK entry: {r[0]} / {r[1]}  [{r[5]}]")
    print("\nprovince                    UMK  UMP-applies  sources-agreeing(min..max)")
    for p in PROVINCES:
        rs = [r for r in kk if r["province"] == p]
        n = len({r["name"] for r in rs})
        nn = sum(r[0] == p for r in no_rows)
        ns = [r["_n"] for r in rs]
        print(f"  {p:26s} {n:3d}  {nn:3d}          {min(ns) if ns else '-'}..{max(ns) if ns else '-'}")
    print("\nCONFLICTS (conflict=1):")
    for r in out:
        if r["conflict"]:
            print(f"  {r['province']} / {r['name']}: {r['wage_idr']}  [{r['_files']}]")
    print("\nFLAGS:")
    for x in flags or ["  none"]:
        print("  " + x.strip())
    if REF.exists():
        print("\nCROSS-CHECK against src\\hargawajar\\reference/minimum_wage_2026.csv:")
        mine = defaultdict(set)
        for r in out:
            mine[(r["level"], r["province"], r["name"])].add(r["wage_idr"])
        bad = 0
        for r in csv.DictReader(open(REF, encoding="utf-8")):
            got = mine.get((r["level"], r["province"], r["name"]))
            if got is None:
                bad += 1
                print(f"  NOT FOUND: {r}")
            elif int(r["wage_idr"]) not in got or len(got) > 1:
                bad += 1
                kind = ("ROUNDING (+-1 rupiah)" if len(got) == 1 and abs(int(r["wage_idr"]) - min(got)) <= 1
                        else "CONFLICTING SOURCES" if int(r["wage_idr"]) in got else "MISMATCH")
                print(f"  {kind} {r['province']} / {r['name']}: reference {r['wage_idr']} vs lake {sorted(got)}")
        print(f"  {bad} reference rows differ or are in conflict")

    build_history(hist_obs)


def build_history(extra: list[dict]) -> None:
    """minimum_wage_history.csv: 2025 values that happen to be printed in the fetched pages."""
    print("\nParsing history sources")
    obs = resolve_names(parse_all(HIST_SOURCES, year_override=2025)) + extra
    ump = defaultdict(list)
    for r in obs:
        if r["level"] == "province":
            ump[(r["year"], r["province"])].append(rnd(r["value"]))
    floor = defaultdict(int)                           # value repeated on one goodstats page
    for r in obs:
        if r["level"] == "city" and r["parser"] == "goodstats":
            floor[(r["file"], rnd(r["value"]))] += 1
    by = defaultdict(list)
    for r in obs:
        if r["level"] == "noumk":
            continue
        if r["level"] == "city" and r["parser"] == "goodstats" and (
                floor[(r["file"], rnd(r["value"]))] >= 3 or any(
                    abs(rnd(r["value"]) - u) <= 1 for u in ump.get((r["year"], r["province"]), []))):
            continue                                   # listed at the UMP: no own UMK that year
        by[(r["year"], r["level"], r["province"], r["kind"], r["key"])].append(r)
    order = {p: i for i, p in enumerate(PROVINCES)}
    rows = []
    for k, rs in by.items():
        for c in cluster(rs):
            b = pick(c)
            rows.append([b["year"], b["level"], b["province"], display(b), rnd(b["value"]), b["url"]])
    rows.sort(key=lambda r: (r[0], r[1] != "province", order[r[2]], r[3]))
    with open(OUT / "minimum_wage_history.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["year", "level", "province", "name", "wage_idr", "source_url"])
        w.writerows(rows)
    print(f"minimum_wage_history.csv: {len(rows)} rows; "
          f"{sum(r[1] == 'province' for r in rows)} province rows, "
          f"{sum(r[1] == 'city' for r in rows)} city/regency rows, years {sorted({r[0] for r in rows})}")


if __name__ == "__main__":
    if "--no-download" not in sys.argv:
        fetch_sources(SOURCES + HIST_SOURCES)
    build()
