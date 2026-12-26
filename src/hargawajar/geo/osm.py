"""Local POI and road index built from the Indonesia OSM extract (Geofabrik).

`build()` reads the .osm.pbf once and stores compact arrays; `Index` answers "what lies within
r km of this point" without any external service.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from ..config import DATA

PBF = DATA / "reference" / "indonesia-latest.osm.pbf"
INDEX_NPZ = DATA / "reference" / "osm_index.npz"
CELL = 0.05  # degrees, ~5.5 km

POI_CODES = {
    "school": 0, "university": 1, "hospital": 2, "market": 3, "bank": 4, "mall": 5,
    "supermarket": 6, "station": 7, "toll": 8, "food": 9, "convenience": 10, "office": 11,
}
_AMENITY = {
    "school": 0, "university": 1, "college": 1, "hospital": 2, "clinic": 2, "marketplace": 3,
    "bank": 4, "restaurant": 9, "cafe": 9, "fast_food": 9,
}
_SHOP = {"mall": 5, "department_store": 5, "supermarket": 6, "convenience": 10}
ROAD_RANK = {
    "motorway": 1, "trunk": 2, "primary": 3, "secondary": 4, "tertiary": 5,
    "unclassified": 6, "residential": 7, "living_street": 8, "service": 8, "pedestrian": 8,
}


def _poi_code(tags) -> int | None:
    v = tags.get("amenity")
    if v in _AMENITY:
        return _AMENITY[v]
    v = tags.get("shop")
    if v in _SHOP:
        return _SHOP[v]
    if tags.get("railway") in ("station", "halt"):
        return 7
    if tags.get("highway") == "motorway_junction" or tags.get("barrier") == "toll_booth":
        return 8
    if "office" in tags:
        return 11
    return None


def _cell_key(lat, lon):
    return (np.floor((np.asarray(lat, dtype=np.float64) + 90) / CELL).astype(np.int64) * 100000
            + np.floor((np.asarray(lon, dtype=np.float64) + 180) / CELL).astype(np.int64))


def _pack(lat, lon, code) -> dict:
    lat = np.asarray(lat, dtype=np.float32)
    lon = np.asarray(lon, dtype=np.float32)
    code = np.asarray(code, dtype=np.int8)
    order = np.argsort(_cell_key(lat, lon), kind="stable")
    lat, lon, code = lat[order], lon[order], code[order]
    keys, starts = np.unique(_cell_key(lat, lon), return_index=True)
    return {"lat": lat, "lon": lon, "code": code, "keys": keys, "starts": starts.astype(np.int64)}


def build(pbf=PBF, out=INDEX_NPZ, log=print) -> dict:
    import osmium

    fp = (osmium.FileProcessor(str(pbf))
          .with_locations()
          .with_filter(osmium.filter.KeyFilter("highway", "amenity", "shop", "railway", "office", "barrier")))
    p_lat, p_lon, p_code = [], [], []
    r_lat, r_lon, r_rank = [], [], []
    n = 0
    for obj in fp:
        n += 1
        if n % 2_000_000 == 0:
            log(f"{n:,} objects read; POI {len(p_lat):,}, road points {len(r_lat):,}")
        tags = obj.tags
        if obj.is_node():
            code = _poi_code(tags)
            if code is not None and obj.location.valid():
                p_lat.append(obj.location.lat); p_lon.append(obj.location.lon); p_code.append(code)
            continue
        if not obj.is_way():
            continue
        pts = [(nd.lat, nd.lon) for nd in obj.nodes if nd.location.valid()]
        if not pts:
            continue
        hw = tags.get("highway")
        if hw:
            base = hw[:-5] if hw.endswith("_link") else hw
            rank = ROAD_RANK.get(base)
            if rank is not None:
                if rank <= 5:  # main road: keep every node so distances are accurate
                    for la, lo in pts:
                        r_lat.append(la); r_lon.append(lo); r_rank.append(rank)
                else:          # local road: the midpoint is enough
                    la, lo = pts[len(pts) // 2]
                    r_lat.append(la); r_lon.append(lo); r_rank.append(rank)
                continue
        code = _poi_code(tags)
        if code is not None:
            p_lat.append(sum(p[0] for p in pts) / len(pts))
            p_lon.append(sum(p[1] for p in pts) / len(pts))
            p_code.append(code)
    poi, road = _pack(p_lat, p_lon, p_code), _pack(r_lat, r_lon, r_rank)
    np.savez(out, **{f"poi_{k}": v for k, v in poi.items()}, **{f"road_{k}": v for k, v in road.items()})
    return {"poi": len(p_lat), "road_points": len(r_lat)}


def haversine_km(lat: float, lon: float, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    p1, p2 = np.radians(lat), np.radians(lats.astype(np.float64))
    dl = np.radians(lons.astype(np.float64)) - np.radians(lon)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(a))


class Layer:
    def __init__(self, lat, lon, code, keys, starts):
        self.lat, self.lon, self.code, self.keys = lat, lon, code, keys
        self.ends = np.append(starts[1:], len(lat))
        self.starts = starts

    def near(self, lat: float, lon: float, radius_km: float) -> tuple[np.ndarray, np.ndarray]:
        """(distance_km, code) of every point within the radius."""
        dlat = radius_km / 111.0
        dlon = radius_km / (111.0 * max(np.cos(np.radians(lat)), 0.2))
        rows = np.arange(np.floor((lat - dlat + 90) / CELL), np.floor((lat + dlat + 90) / CELL) + 1, dtype=np.int64)
        cols = np.arange(np.floor((lon - dlon + 180) / CELL), np.floor((lon + dlon + 180) / CELL) + 1, dtype=np.int64)
        wanted = (rows[:, None] * 100000 + cols[None, :]).ravel()
        pos = np.searchsorted(self.keys, wanted)
        ok = (pos < len(self.keys)) & (self.keys[np.minimum(pos, len(self.keys) - 1)] == wanted)
        if not ok.any():
            return np.empty(0), np.empty(0, dtype=np.int8)
        idx = np.concatenate([np.arange(self.starts[p], self.ends[p]) for p in pos[ok]])
        d = haversine_km(lat, lon, self.lat[idx], self.lon[idx])
        m = d <= radius_km
        return d[m], self.code[idx][m]


class Index:
    def __init__(self, path=INDEX_NPZ):
        z = np.load(path)
        self.poi = Layer(*(z[f"poi_{k}"] for k in ("lat", "lon", "code", "keys", "starts")))
        self.road = Layer(*(z[f"road_{k}"] for k in ("lat", "lon", "code", "keys", "starts")))


@lru_cache(maxsize=1)
def get_index() -> Index:
    if not INDEX_NPZ.exists():
        raise FileNotFoundError(
            f"OSM index not found ({INDEX_NPZ}). Run `hargawajar osm` after downloading {PBF.name}."
        )
    return Index()
