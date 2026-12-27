"""Facts that only the ad text gives: a price quoted per m2 or per are, the kind of land, finish, and the estate name."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .geo.names import GENERIC, VAGUE, words

# "2,5 jt/m2", "500 juta per are", "1.200.000/m2"
_UNIT = re.compile(r"(\d+(?:[.,]\d+)*)\s*(jutaan|jutan|juta|jt|ribuan|ribu|rb|milyar|miliar|m)?(?:an)?\s*(?:/|\bper\b)\s*"
                   r"(m2|m²|meter|mtr|m|are|hektare|hektar|ha|tumbak|bata)(?![a-z0-9])", re.I)
_SCALE = {"j": 1e6, "r": 1e3, "m": 1e9}
_M2 = {"are": 100.0, "hektare": 1e4, "hektar": 1e4, "ha": 1e4, "tumbak": 14.0, "bata": 14.0}

TEXT_FLAGS = {
    "farmland": re.compile(r"\bsawah\b|\bkebun\b|perkebunan|tegalan|\bladang\b|(?:zona|jalur|lahan)\W*hijau|\blp2b\b", re.I),
    "premium": re.compile(r"mewah|luxur|premium|eksklusif|exclusive|marmer|smart ?home|private lift|lift pribadi", re.I),
    "beachfront": re.compile(r"beach ?front|(?:pinggir|tepi|depan|bibir) (?:pantai|laut)|los pantai", re.I),
    "subsidised": re.compile(r"(?:rumah|kpr|perumahan|unit)\s+(?:ber)?subsidi", re.I),
}
# "view sawah" describes the view, not the land
_VIEW = re.compile(r"(?:view|pemandangan|dekat|hamparan|samping|belakang|depan)\s+(?:\w+\s+)?(?:sawah|kebun)", re.I)


def unit_price(text: str) -> tuple[float, float] | None:
    """(amount in rupiah as quoted, m2 per unit) of the first plausible price per area in the text."""
    for m in _UNIT.finditer(text or ""):
        num, scale, unit = m.group(1), (m.group(2) or "").lower(), m.group(3).lower()
        if scale:
            v = float(num.replace(",", ".")) if num.count(".") + num.count(",") <= 1 else float("nan")
            v *= _SCALE[scale[0]]
        else:
            v = float(re.sub(r"[.,]", "", num)) if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", num) else float("nan")
        per = _M2.get(unit, 1.0)
        if np.isfinite(v) and 3e4 <= v / per <= 5e8:
            return v, per
    return None


def fix_unit_prices(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Land ads whose price field holds the price of one m2 or one are: multiply by the area.

    Only when the price field equals the quoted unit price (within 5%) and the land is clearly larger than one unit.
    """
    df = df.copy()
    df["price_fixed"] = False
    land = df[df["property_type"].eq("land") & df["listing_type"].eq("sale") & df["price"].notna() & df["land_area"].notna()]
    for i, r in land.iterrows():
        u = unit_price(f"{r['title'] or ''} | {r['description'] or ''}")
        if u and abs(r["price"] / u[0] - 1) < 0.05 and r["land_area"] > 1.5 * u[1]:
            df.at[i, "price"], df.at[i, "price_fixed"] = u[0] / u[1] * r["land_area"], True
    return df, int(df["price_fixed"].sum())


def flags(title, description) -> dict[str, float]:
    t = f"{title or ''} | {description or ''}"
    out = {f"x_{k}": float(bool(p.search(t if k != "farmland" else _VIEW.sub(" ", t)))) for k, p in TEXT_FLAGS.items()}
    return out


def add_flags(df: pd.DataFrame) -> pd.DataFrame:
    f = pd.DataFrame([flags(t, d) for t, d in zip(df["title"], df["description"])], index=df.index)
    return df.drop(columns=[c for c in f if c in df]).join(f)


SALES = set("""di dan dekat dengan ke dari siap huni pakai bangun strategis strategi cocok untuk buat usaha bagus murah termurah nego jual dijual sewa
disewakan disewa cepat butuh harga lokasi sangat asri damai nyaman aman bebas banjir baru lama mewah minimalis modern furnished furnish full semi unfurnished
kosong lantai lt kamar kt km br bedroom studio tipe type unit m2 m meter luas lebar hadap depan samping belakang pinggir tepi mainroad main road akses tol
investasi komersial residensial komersil rumah tanah ruko apartemen apartment apartement jl jln jalan no blok kota kabupaten kab kecamatan kec kelurahan kel
jakarta selatan utara barat timur pusat view posisi hook hoek shm hgb bu rapi terawat cantik indah2 nol poros""".split())


def phrases(title) -> list[str]:
    """Candidate estate or building names, longest first (2-4 words, no generic word at either end)."""
    w = words(title)
    out = []
    for n in (4, 3, 2):
        for i in range(len(w) - n + 1):
            g = w[i:i + n]
            if g[0] in GENERIC or g[-1] in GENERIC or g[0].isdigit() or " ".join(g) in VAGUE or SALES.intersection(g):
                continue
            out.append(" ".join(g))
    return out


MIN_ADS, MAX_SPREAD_KM = 3, 1.5


def place_keys(df: pd.DataFrame) -> pd.Series:
    """The estate or building an ad belongs to, learned from the ads themselves.

    A phrase counts as a place name when at least three ads in the same city use it and those ads lie close together; sales
    talk ("siap huni") is spread over the whole city and drops out. Prices are not used. Each ad gets its most common name.
    """
    p = pd.DataFrame({"city": df["city"], "lat": df["lat"], "lon": df["lon"], "key": [sorted(set(phrases(t))) for t in df["title"]]})
    p = p.explode("key").dropna(subset=["key", "city"])
    g = p.groupby(["city", "key"])
    p["n"] = g["lat"].transform("size")
    p = p[p["n"] >= MIN_ADS]
    g = p.groupby(["city", "key"])
    p["off"] = 111.0 * np.hypot(p["lat"] - g["lat"].transform("median"),
                                (p["lon"] - g["lon"].transform("median")) * np.cos(np.radians(p["lat"])))
    p = p[(p["off"] <= MAX_SPREAD_KM).groupby([p["city"], p["key"]]).transform("mean") >= 0.8]
    p["words"] = p["key"].str.count(" ")
    best = p.sort_values(["n", "words", "key"], ascending=[False, False, True])
    best = best[~best.index.duplicated()]["key"]
    return best.reindex(df.index).astype(object).where(lambda s: s.notna(), None)


def match_place(name: str | None, known: set[str]) -> str | None:
    """The known place the user's estate name refers to."""
    if not name:
        return None
    found = [k for k in phrases(name) if k in known]
    return found[0] if found else None
