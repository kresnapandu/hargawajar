"""Numeric location features for one point: POI distances, road class, road density."""
from __future__ import annotations

import numpy as np

from .osm import POI_CODES, get_index

POI_RADIUS_KM = 3.0
NONE_KM = 4.0          # "none within the radius"
TOLL_RADIUS_KM = 6.0
TOLL_NONE_KM = 8.0
NO_ROAD_RANK = 9

NEAREST = {
    "dist_school_km": "school", "dist_university_km": "university",
    "dist_hospital_km": "hospital", "dist_market_km": "market", "dist_bank_km": "bank",
    "dist_mall_km": "mall", "dist_supermarket_km": "supermarket", "dist_station_km": "station",
}
COUNTS = {
    "n_food": ("food",), "n_retail": ("mall", "supermarket", "convenience"),
    "n_school": ("school", "university"), "n_bank": ("bank",), "n_office": ("office",),
}
FEATURE_NAMES = (
    list(NEAREST)
    + ["dist_toll_km", "dist_major_road_km", "dist_arterial_km", "near_road_rank",
       "near_road_dist_km", "road_points_500m", "major_road_points_1km"]
    + [f"{k}_{r}km" for k in COUNTS for r in (1, 3)]
    + ["poi_total_1km"]
)


def for_point(lat: float, lon: float) -> dict[str, float]:
    ix = get_index()
    d, c = ix.poi.near(lat, lon, TOLL_RADIUS_KM)
    f: dict[str, float] = {}
    for name, cat in NEAREST.items():
        m = (c == POI_CODES[cat]) & (d <= POI_RADIUS_KM)
        f[name] = float(d[m].min()) if m.any() else NONE_KM
    m = c == POI_CODES["toll"]
    f["dist_toll_km"] = float(d[m].min()) if m.any() else TOLL_NONE_KM

    rd, rr = ix.road.near(lat, lon, POI_RADIUS_KM)
    major, arterial = rr <= 5, rr <= 3
    f["dist_major_road_km"] = float(rd[major].min()) if major.any() else NONE_KM
    f["dist_arterial_km"] = float(rd[arterial].min()) if arterial.any() else NONE_KM
    near = rd <= 0.5
    if near.any():  # nearest road of any class: approximates "the road in front of the property"
        i = int(np.argmin(np.where(near, rd, np.inf)))
        f["near_road_rank"], f["near_road_dist_km"] = float(rr[i]), float(rd[i])
    else:
        f["near_road_rank"], f["near_road_dist_km"] = float(NO_ROAD_RANK), 0.5
    f["road_points_500m"] = float(near.sum())
    f["major_road_points_1km"] = float((major & (rd <= 1.0)).sum())

    for name, cats in COUNTS.items():
        m = np.isin(c, [POI_CODES[x] for x in cats])
        for r in (1, 3):
            f[f"{name}_{r}km"] = float((m & (d <= r)).sum())
    f["poi_total_1km"] = float(((c != POI_CODES["toll"]) & (d <= 1.0)).sum())
    return f
