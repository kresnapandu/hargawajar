"""Listings from portals other than Pinhome (data/lake/listings_extra), mapped to the main schema.

- Area names are matched to the official village table, so "Tangerang / Balaraja" becomes
  "Kabupaten Tangerang".
- Coordinates: per-listing pins are used as they are; otherwise the village point or the
  district centre. Listings known only by city are dropped.
- 99.co republishes Rumah123 ads; the copies are dropped through `extra.r123_id`.
"""
from __future__ import annotations

import json
import sqlite3
from functools import lru_cache

import numpy as np
import pandas as pd

from .config import DATA
from .geo.villages import TABLE, norm
from .geo.osm import haversine_km

EXTRA_DB = DATA / "lake" / "listings_extra" / "listings_extra.sqlite"
MAX_PIN_KM = 40.0  # a pin this far from the stated area is treated as wrong

# Province spelling used by Pinhome (the main training data).
_PROVINCE = {"Aceh": "Aceh (NAD)", "Nusa Tenggara Timur": "Nusa Tenggara Timur (NTT)",
             "Nusa Tenggara Barat": "Nusa Tenggara Barat (NTB)",
             "Daerah Khusus Ibukota Jakarta": "DKI Jakarta", "Jakarta": "DKI Jakarta",
             "Daerah Khusus Jakarta": "DKI Jakarta",
             "Daerah Istimewa Yogyakarta": "DI Yogyakarta", "Yogyakarta": "DI Yogyakarta"}


@lru_cache(maxsize=1)
def _gazetteer():
    t = pd.read_parquet(TABLE, columns=["province", "city", "district", "village",
                                        "inside_lat", "inside_lon"])
    t["k"], t["c"], t["d"] = (t[x].map(norm) for x in ("city", "district", "village"))
    districts = t.groupby(["k", "c"]).agg(province=("province", "first"), city=("city", "first"),
                                    n=("city", "nunique"), lat=("inside_lat", "mean"),
                                    lon=("inside_lon", "mean"))
    # "Kota X" and "Kabupaten X" normalise to the same key; districts named in both are ambiguous.
    districts = districts[districts["n"] == 1]
    villages = t.groupby(["k", "d"]).agg(province=("province", "first"), city=("city", "first"),
                                     n=("d", "size"), lat=("inside_lat", "first"),
                                     lon=("inside_lon", "first"))
    villages = villages[villages["n"] == 1]
    pack = lambda f: {i: (r.province, r.city, r.lat, r.lon) for i, r in zip(f.index, f.itertuples())}
    return pack(districts), pack(villages)


def _official_city(name: str) -> str:
    """Match Pinhome's spelling: 'Kab. Bandung', 'Kota Jakarta Selatan'."""
    s = name.replace("Kota Administrasi", "Kota").replace("Kota Adm.", "Kota")
    return s.replace("Kabupaten Administrasi ", "Kab. ").replace("Kabupaten Adm. ", "Kab. ").replace("Kabupaten ", "Kab. ")


def _place(city, district, lat, lon, precision):
    districts, villages = _gazetteer()
    key = (norm(city), norm(district))
    hit_d, hit_k = villages.get(key), districts.get(key)
    hit = hit_d or hit_k
    if precision == "listing" and not pd.isna(lat):
        if hit and haversine_km(lat, lon, np.array([hit[2]]), np.array([hit[3]]))[0] > MAX_PIN_KM:
            return None
        return (*(hit[:2] if hit else (None, None)), lat, lon, "listing")
    if hit_k:  # name shared by a village and a district: assume the district (more common)
        return (*hit_k, "district")
    if hit_d:
        return (*hit_d, "subdistrict")
    if precision in ("district", "shared_point") and not pd.isna(lat):
        return None, None, lat, lon, "district"
    return None


def load_extra(log=print) -> pd.DataFrame:
    if not EXTRA_DB.exists():
        return pd.DataFrame()
    with sqlite3.connect(EXTRA_DB, timeout=60) as con:
        d = pd.read_sql_query("SELECT * FROM listings", con)
    n0 = len(d)
    ex = d.pop("extra").map(lambda s: json.loads(s) if s else {})
    r123 = {str(e.get("source_id")) for e, s in zip(ex, d["source"]) if s == "rumah123"}
    dup = (d["source"] == "99co") & ex.map(lambda e: str(e.get("r123_id")) in r123)
    d = d[~dup].reset_index(drop=True)

    placed = [_place(r.city, r.district, r.lat, r.lon, r.geo_precision) for r in d.itertuples()]
    ok = np.array([p is not None for p in placed])
    d = d[ok].reset_index(drop=True)
    p = pd.DataFrame([x for x in placed if x is not None], columns=["prov", "city", "la", "lo", "prec"])
    d["lat"], d["lon"], d["geo_precision"] = p["la"].astype(float), p["lo"].astype(float), p["prec"]
    d["province"] = p["prov"].fillna(d["province"]).replace(_PROVINCE)
    d["city"] = p["city"].map(_official_city, na_action="ignore").fillna(d["city"])
    log(f"other portals: {n0} listings, 99.co copies dropped {int(dup.sum())}, "
        f"without location dropped {int((~ok).sum())}, kept {len(d)} {d['source'].value_counts().to_dict()}")
    return d


def fill_city_centers(df: pd.DataFrame) -> pd.DataFrame:
    """Fill city centre points from other listings in the same city."""
    c = df.dropna(subset=["city_lat"]).groupby("city")[["city_lat", "city_lon"]].first()
    for col in ("city_lat", "city_lon"):
        df[col] = df[col].fillna(df["city"].map(c[col]))
    return df
