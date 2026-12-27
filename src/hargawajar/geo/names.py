"""Places an ad by the names it mentions: estate, apartment building, village or street.

`python -m hargawajar.geo.names` builds data/reference/place_names.parquet from the Overture Maps tables in data/lake/.
Many ads carry only a district point. If the text names a street or estate whose known positions near that point lie close
together, the ad is moved there. Names that occur in several separate spots nearby are ambiguous and are ignored.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import numpy as np
import pandas as pd

from ..config import DATA

TABLE = DATA / "reference" / "place_names.parquet"
GENERIC = {"perumahan", "perum", "komplek", "kompleks", "complex", "cluster", "klaster", "apartemen", "apartment", "apartement",
           "apt", "ruko", "rukan", "the", "kawasan", "villa", "vila", "kavling", "kaveling", "town", "house", "tower", "blok",
           "rumah", "tanah", "gedung", "jalan", "jln", "jl", "raya", "gang", "gg", "no", "nomor", "lantai", "desa", "kampung", "dekat",
           "di", "dan", "rt", "rw", "daerah", "kota", "area", "lokasi", "pusat", "murah", "dijual", "disewakan", "jual", "sewa", "subsidi"}
VAGUE = {"business park", "industrial park", "residence", "utama", "barat", "timur", "utara", "selatan", "tengah", "pasar", "karya", "buntu",
         "besar", "lebar", "depan", "utama barat", "tembus", "poros", "provinsi", "nasional", "protokol", "lingkar", "desa", "mobil", "aspal"}
STREET = re.compile(r"\b(?:jalan|jln|jl)\b\s*((?:[a-z0-9]+\s*){1,6})")
ESTATE = (r"perumahan|perum\b|cluster|klaster|residence|apartemen|apartment|komplek|regency|griya|estate|village|garden|"
          r"\bcity\b|\bpark\b|\bhills?\b|\bindah\b|permai|asri|town")
REACH_KM = {"district": 9.0, "subdistrict": 3.0}
SPREAD_KM = 1.2     # farther apart than this = not one place


def words(text) -> list[str]:
    if not isinstance(text, str):
        return []
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s.replace("'", ""))


def key(text) -> str:
    """Normal form of an estate or building name; generic words at both ends are dropped."""
    w = words(text)
    while w and w[0] in GENERIC:
        w = w[1:]
    while w and w[-1] in GENERIC:
        w = w[:-1]
    return " ".join(w)


def build(log=print) -> int:
    import duckdb

    c = duckdb.connect()
    c.execute("set threads=4")
    src = lambda t: f"read_parquet('{(DATA / 'lake' / 'overture' / t).as_posix()}/*.parquet')"
    at = "(bbox.ymin+bbox.ymax)/2 lat, (bbox.xmin+bbox.xmax)/2 lon"
    q = lambda kind, t, where: (f"select '{kind}' kind, names.primary as name, {at} from {src(t)} "
                                f"where names.primary is not null and ({where})")
    t = c.sql(" union all ".join([
        q("estate", "base/land_use", "class in ('residential','commercial','retail','construction','industrial')"),
        q("estate", "divisions/division", "subtype in ('neighborhood','microhood','macrohood') or class='hamlet'"),
        q("estate", "places/place", f"regexp_matches(lower(names.primary), '{ESTATE}')"),
        q("village", "divisions/division", "class='village'"),
        q("street", "transportation/segment", "subtype='road'")])).df()
    t = t[t["lat"].between(-11.5, 6.5) & t["lon"].between(94.5, 141.5)]
    street = t["kind"].eq("street")
    t["key"] = [re.sub(r"^(jalan|jln|jl)\s+", "", " ".join(words(n))) if s else key(n) for n, s in zip(t["name"], street)]
    t = t[t["key"].str.len() >= 4]
    t["lat"], t["lon"] = t["lat"].round(3), t["lon"].round(3)
    t = t.drop_duplicates(["kind", "key", "lat", "lon"])[["kind", "key", "lat", "lon"]].sort_values(["kind", "key"])
    t.to_parquet(TABLE, index=False)
    log(t["kind"].value_counts().to_dict())
    return len(t)


@lru_cache(maxsize=1)
def _admin() -> set[str]:
    """Names of districts, cities and provinces: too large to serve as a position."""
    v = pd.read_parquet(DATA / "lake" / "admin_public" / "village_points.parquet", columns=["province", "city", "district"])
    names = set().union(*(set(v[c].dropna().unique()) for c in v))
    return {re.sub(r"^((kab|kabupaten|kota|adm|administrasi) )+", "", " ".join(words(n))) for n in names}


@lru_cache(maxsize=1)
def _index():
    if not TABLE.exists():
        return None
    t = pd.read_parquet(TABLE)
    pos = t[["lat", "lon"]].to_numpy()
    kinds = {}
    for kind, g in t.reset_index(drop=True).groupby("kind"):
        k = g["key"].to_numpy()
        cut = np.flatnonzero(np.r_[True, k[1:] != k[:-1], True])
        kinds[kind] = {k[a]: (g.index[a], g.index[b - 1] + 1) for a, b in zip(cut[:-1], cut[1:])}
    return pos, kinds


def _spot(kind: str, name: str, lat0: float, lon0: float, reach: float):
    pos, kinds = _index()
    r = kinds.get(kind, {}).get(name)
    if r is None:
        return None
    p = pos[r[0]:r[1]]
    xy = np.column_stack([(p[:, 0] - lat0) * 111.0, (p[:, 1] - lon0) * 111.0 * np.cos(np.radians(lat0))])
    xy = xy[np.hypot(xy[:, 0], xy[:, 1]) <= reach]
    if not len(xy):
        return None
    mid = np.median(xy, axis=0)
    if np.quantile(np.hypot(*(xy - mid).T), 0.8) > SPREAD_KM:
        return None
    return float(lat0 + mid[0] / 111.0), float(lon0 + mid[1] / 111.0 / np.cos(np.radians(lat0)))


def find(title, description, lat0: float, lon0: float, reach: float) -> tuple[float, float, str, str] | None:
    """(lat, lon, kind, name) of the most telling name in the ad, or None."""
    if _index() is None:
        return None
    w = words(title)
    # Pinhome titles end in "di <address typed by the seller>".
    last = max((i for i, x in enumerate(w) if x == "di"), default=-1)
    tail = w[last + 1:] if last >= 0 else []
    for kind in ("estate", "street", "village") if reach > 5 else ("estate", "street"):     # a village is no news there
        if kind == "street":
            names = []
            for text in (" ".join(w), " ".join(words(description)[:120])):
                for m in STREET.finditer(text):
                    s = m.group(1).split()
                    names += [" ".join(s[:n]) for n in range(len(s), 0, -1)]
        else:
            names = []
            for n in (5, 4, 3, 2, 1):
                for part in (tail, w):
                    for i in range(len(part) - n + 1):
                        g = part[i:i + n]
                        if g[0] in GENERIC or g[-1] in GENERIC or (n == 1 and (kind == "estate" or part is w or len(g[0]) < 5)):
                            continue
                        names.append(" ".join(g))
        for name in dict.fromkeys(names):
            if len(name) >= 5 and name not in VAGUE and name not in _admin() and (hit := _spot(kind, name, lat0, lon0, reach)):
                return *hit, kind, name
    return None


def refine(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Move ads without their own pin to the place they name."""
    df = df.copy()
    df["place_name"] = None
    moved: dict[str, int] = {}
    if _index() is None:
        return df, moved
    for i, r in df[df["geo_precision"].isin(list(REACH_KM))].iterrows():
        hit = find(r["title"], r["description"], r["lat"], r["lon"], REACH_KM[r["geo_precision"]])
        if hit:
            df.at[i, "lat"], df.at[i, "lon"], df.at[i, "geo_precision"], df.at[i, "place_name"] = hit[0], hit[1], hit[2], hit[3]
            moved[hit[2]] = moved.get(hit[2], 0) + 1
    return df, moved


if __name__ == "__main__":
    print(build(), "names")
