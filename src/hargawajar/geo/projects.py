"""New toll gates and stations: recently opened, under construction, or only planned.

`python -m hargawajar.geo.projects` reads them from the OpenStreetMap extract into data/reference/projects.parquet (4 minutes).
They are shown as information. They do not change the price or the growth projection: see scripts/projects_effect.py.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from ..config import DATA
from .osm import PBF, haversine_km

TABLE = DATA / "reference" / "projects.parquet"
BUILDING, PLANNED = "under construction", "planned"
KINDS = {"motorway": "toll road", "trunk": "main road", "motorway_link": "toll road", "rail": "railway", "main": "railway",
         "railway": "railway", "subway": "MRT line", "light_rail": "LRT line", "station": "railway station"}
SHOW_KM = {"toll road": 5.0, "main road": 2.0}      # rail matters mostly within walking or short riding distance
SHOW_RAIL_KM = 3.0

# Opening dates from the Wikipedia articles of each line (id/en, read 27 December 2026); names as in OpenStreetMap.
OPENED = {
    "toll": {"2020-07-03": ["Sawangan"], "2020-11-10": ["Jatikarya"], "2021-04-01": ["Pamulang", "Rawa Mekar Jaya"],
             "2021-07-31": ["Telaga Asih"], "2022-01-25": ["Jatinangor", "Pamulihan"], "2022-09-21": ["BSD", "Gabus"],
             "2022-12-15": ["Sumedang", "Cimalaka"], "2022-12-23": ["Krukut"], "2023-04-01": ["Tarumajaya"], "2023-04-16": ["Nagrak"],
             "2023-07-11": ["Paseh", "Ujungjaya"], "2023-08-04": ["Parungkuda"], "2024-01-08": ["Cinere"],
             "2024-07-10": ["Narogong", "Burangkeng", "Setu Bekasi"], "2024-09-20": ["Karanganom/Polanharjo", "Klaten"],
             "2024-09-30": ["Legok", "Situ Gadung"], "2025-07-02": ["Jogonalan"]},
    "rail": {"2023-08-28": ["Taman Mini", "Cikoko", "Pancoran", "Kampung Rambutan", "Harjamukti", "Jatimulya", "Bekasi Barat", "Cikunir 2",
                            "Cikunir 1", "Jatibening Baru", "Ciracas", "Ciliwung", "Halim"],
             "2023-10-02": ["Tegalluar Summarecon", "Padalarang", "Karawang"]},
}


def build(pbf=PBF, log=print) -> int:
    import osmium

    ways, points, refs = [], [], set()
    reader = osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_filter(osmium.filter.KeyFilter("highway", "railway"))
    for o in reader:
        hw, rw, t = o.tags.get("highway"), o.tags.get("railway"), o.tags
        name = t.get("name")
        if o.is_node():
            if hw == "motorway_junction" and name:
                points.append(("gate", name, None, o.lat, o.lon))
            elif rw in ("station", "halt", "stop") and name:
                points.append(("station", name, t.get("network"), o.lat, o.lon))
            continue
        for tag, value in (("highway", hw), ("railway", rw)):
            if value in ("construction", "proposed"):
                what = t.get("construction") if value == "construction" else t.get("proposed")
                if tag == "highway" and what not in KINDS:
                    continue
                kind = KINDS.get(what, "railway")
                if name and "MRT" in name:
                    kind = "MRT line"
                elif name and "LRT" in name:
                    kind = "LRT line"
                r = [n.ref for n in o.nodes][::5] + [o.nodes[-1].ref]
                refs.update(r)
                ways.append((BUILDING if value == "construction" else PLANNED, name, kind, r))
    pos = {n.id: (n.lat, n.lon) for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(refs))}
    rows = [(s, n, k, *pos[r]) for s, n, k, rs in ways for r in rs if r in pos] + points
    t = pd.DataFrame(rows, columns=["status", "name", "kind", "lat", "lon"]).drop_duplicates()
    t.to_parquet(TABLE, index=False)
    log(t["status"].value_counts().to_dict())
    return len(t)


@lru_cache(maxsize=1)
def table() -> pd.DataFrame | None:
    return pd.read_parquet(TABLE) if TABLE.exists() else None


def openings() -> pd.DataFrame:
    """Position and date of the gates and stations opened since 2020 (Java only)."""
    t = table()
    out = []
    for kind, status in (("toll", "gate"), ("rail", "station")):
        p = t[(t["status"] == status) & t["lon"].between(105, 115) & t["lat"].between(-8.9, -5.8)]
        if kind == "rail":
            p = p[p["kind"].fillna("").str.contains("LRT Jabodebek|KCIC|Whoosh|Kereta Cepat")]
        for date, names in OPENED[kind].items():
            for n in names:
                q = p[p["name"] == n]
                if len(q):
                    out.append({"kind": kind, "name": n, "date": pd.Timestamp(date), "lat": q["lat"].median(), "lon": q["lon"].median()})
    return pd.DataFrame(out)


def english(name: str) -> str:
    """'Jalan Tol Serang–Panimbang' -> 'Serang–Panimbang toll road'."""
    for start, end in (("Jalan Tol ", " toll road"), ("Simpang Susun ", " interchange"), ("MRT Jakarta Jalur ", " line, MRT Jakarta"),
                       ("Jalur Kereta Api ", " railway"), ("Jalur KA ", " railway")):
        if name.startswith(start):
            return name[len(start):].replace("Utara-Selatan", "North-South").replace("Timur-Barat", "East-West") + end
    return name


def near(lat: float, lon: float) -> list[dict]:
    """Roads and lines being built or planned near a point, closest first; one row per project."""
    t = table()
    if t is None:
        return []
    t = t[t["status"].isin([BUILDING, PLANNED])]
    km = haversine_km(lat, lon, t["lat"].to_numpy(), t["lon"].to_numpy())
    t = t.assign(km=km)[km <= t["kind"].map(SHOW_KM).fillna(SHOW_RAIL_KM).to_numpy()]
    # Unnamed pieces are usually ramps of a named project next to them.
    named = t[t["name"].notna() & ~t["name"].fillna("").str.contains("ramp", case=False)]
    t = named if len(named) else t
    t = t.assign(name=t["name"].fillna("unnamed")).sort_values("km").drop_duplicates(["name", "kind"])
    return [{"name": None if r.name_ == "unnamed" else english(r.name_), "kind": r.kind, "status": r.status, "km": round(float(r.km), 1)}
            for r in t.rename(columns={"name": "name_"}).head(4).itertuples()]


if __name__ == "__main__":
    print(build(), "points")
