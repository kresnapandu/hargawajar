"""Zona Nilai Tanah (ZNT, land value zones) of DKI Jakarta (Jakarta Satu): vacant land value per m2.

Covers mainland DKI Jakarta only; the latest vintage is June 2022. Outside Jakarta every
feature here is NaN.
"""
from __future__ import annotations

import json
from functools import lru_cache

import numpy as np

from ..config import DATA
from .osm import haversine_km

ZNT_GEOJSON = DATA / "lake" / "gt_landvalue" / "jakarta_znt_jakartasatu" / "zona_nilai_tanah.geojson"
ZNT_YEAR = 2022
AREA_RADIUS_KM = 1.5
FEATURE_NAMES = ["znt_point", "znt_area_med"]
_BBOX = (-6.40, 106.65, -6.05, 107.00)  # lat_min, lon_min, lat_max, lon_max


class ZNT:
    def __init__(self, path=ZNT_GEOJSON):
        from shapely import STRtree
        from shapely.geometry import shape

        feats = json.loads(path.read_text(encoding="utf-8"))["features"]
        geoms, means, kota = [], [], []
        for f in feats:
            v = f["properties"].get("mean")
            if not v or v <= 0 or not f.get("geometry"):
                continue  # zone without a value
            geoms.append(shape(f["geometry"]))
            means.append(float(v))
            kota.append(f["properties"].get("wilayah") or "")
        self.geoms, self.mean, self.kota = geoms, np.array(means), kota
        self.tree = STRtree(geoms)
        pts = [g.representative_point() for g in geoms]
        self.lat = np.array([p.y for p in pts])
        self.lon = np.array([p.x for p in pts])

    def features(self, lat: float, lon: float) -> dict[str, float]:
        out = dict.fromkeys(FEATURE_NAMES, float("nan"))
        if not (_BBOX[0] <= lat <= _BBOX[2] and _BBOX[1] <= lon <= _BBOX[3]):
            return out
        from shapely.geometry import Point

        hit = self.tree.query(Point(lon, lat), predicate="within")
        if len(hit):
            out["znt_point"] = float(self.mean[hit[0]])
        near = haversine_km(lat, lon, self.lat, self.lon) <= AREA_RADIUS_KM
        if near.any():
            out["znt_area_med"] = float(np.median(self.mean[near]))
        return out


@lru_cache(maxsize=1)
def get_znt() -> ZNT | None:
    return ZNT() if ZNT_GEOJSON.exists() else None


def znt_features(lat: float, lon: float) -> dict[str, float]:
    z = get_znt()
    return z.features(lat, lon) if z else dict.fromkeys(FEATURE_NAMES, float("nan"))
