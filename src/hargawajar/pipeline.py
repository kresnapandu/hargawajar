"""Raw listings -> training-ready feature table."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import db
from .adtext import add_flags, fix_unit_prices, place_keys
from .clean import clean, normalize_labels
from .config import CACHE, FEATURES_PARQUET
from .geo import features as geo
from .geo.osm import haversine_km
from .geo.growth import growth_features
from .attributes import defaults_for_rows, merge_extracted
from .rules import load as load_extracted  # keyword rules; Claude results override if present
from .geo.history import history_features
from .geo.risk import risk_features, risk_table
from .geo.names import refine as refine_to_name
from .geo.villages import refine as refine_to_village
from .geo.socio import socio_features
from .geo.worldpop import density
from .geo.znt import ZNT_YEAR, get_znt, znt_features
from .reference import minimum_wage
from .sources import fill_city_centers, load_extra

LOC_CACHE = CACHE / "location_features.parquet"  # delete when a location feature definition changes
RISK_CACHE = CACHE / "risk_features.parquet"     # same, for geo/risk.py


def location_features(lat: float, lon: float) -> dict[str, float]:
    """Everything that depends only on the point, including hazards and nuisances."""
    return {**_surroundings(lat, lon), **risk_features(lat, lon)}


def _surroundings(lat: float, lon: float) -> dict[str, float]:
    """POI, roads, density, ZNT, building growth, history, wealth."""
    f = geo.for_point(lat, lon)
    f["pop_density"], f["pop_density_area"] = density(lat, lon)
    f.update(znt_features(lat, lon))
    f.update(growth_features(lat, lon))
    f.update(history_features(lat, lon))
    f.update(socio_features(lat, lon))
    return f


def context_features(lat, lon, province, city, city_lat, city_lon) -> dict[str, float]:
    wage, _ = minimum_wage(province, city)
    dist = (float(haversine_km(lat, lon, np.array([city_lat]), np.array([city_lon]))[0])
            if city_lat is not None and not pd.isna(city_lat) else float("nan"))
    return {"min_wage": wage, "dist_city_center_km": dist}


ZNT_ROW_AREA = 200.0  # m2; reference area of ZNT training rows (zone values are per m2)


def znt_training_rows(listings: pd.DataFrame) -> pd.DataFrame:
    """One 'land for sale' row per Jakarta ZNT (land value zone), at the zone's representative point.

    These are official assessed values (not asking prices), marked source='znt' so the model can
    tell their level apart from listings through the `source_kind` feature.
    """
    z = get_znt()
    if z is None:
        return pd.DataFrame()
    city = {"JAKARTA SELATAN": "Kota Jakarta Selatan", "JAKARTA PUSAT": "Kota Jakarta Pusat",
            "JAKARTA BARAT": "Kota Jakarta Barat", "JAKARTA TIMUR": "Kota Jakarta Timur",
            "JAKARTA UTARA": "Kota Jakarta Utara"}
    rows = pd.DataFrame({
        "source": "znt", "listing_type": "sale", "property_type": "land",
        "price": z.mean * ZNT_ROW_AREA, "ppm2": z.mean, "area": ZNT_ROW_AREA,
        "land_area": ZNT_ROW_AREA, "lat": z.lat, "lon": z.lon, "province": "DKI Jakarta",
        "city": [city.get(k.upper().strip()) for k in z.city],
        "geo_precision": "zone", "posted_at": f"{ZNT_YEAR}-06-30T00:00:00Z",
    })
    centers = listings.dropna(subset=["city_lat"]).groupby("city")[["city_lat", "city_lon"]].first()
    return rows.join(centers, on="city")


WORKERS = 4


def _loc_chunk(points: list[tuple[float, float]]) -> list[dict]:
    return [{"lat_r": la, "lon_r": lo, **_surroundings(la, lo)} for la, lo in points]


def _risk_chunk(points: list[tuple[float, float]]) -> list[dict]:
    lat, lon = zip(*points)
    return risk_table(lat, lon).assign(lat_r=lat, lon_r=lon).to_dict("records")


def _loc_rows(points: list[tuple[float, float]], log, chunk=_loc_chunk) -> list[dict]:
    """Compute in parallel; chunks stay spatially ordered so the tile cache remains useful."""
    if len(points) < 200:
        return chunk(points)
    from concurrent.futures import ProcessPoolExecutor

    chunks = [points[i:i + 100] for i in range(0, len(points), 100)]
    rows: list[dict] = []
    with ProcessPoolExecutor(WORKERS) as pool:
        for i, part in enumerate(pool.map(chunk, chunks), 1):
            rows += part
            if i % 20 == 0:
                log(f"  location features {len(rows)}/{len(points)}")
    return rows


def _drop_cross_portal(df: pd.DataFrame) -> pd.DataFrame:
    """Same ad on two portals: identical type, city, price and areas. Pinhome is kept first."""
    key = ["listing_type", "property_type", "city", "price", "land_area", "building_area"]
    order = df["source"].ne("pinhome").astype(int)
    d = df.assign(_o=order).sort_values("_o", kind="stable")
    dup = d.duplicated(key, keep="first") & (d["_o"] == 1)
    return d[~dup].drop(columns="_o").sort_index().reset_index(drop=True)


def _location_table(pts: pd.DataFrame, log, cache=LOC_CACHE, chunk=_loc_chunk) -> pd.DataFrame:
    """Location features per point; only points missing from the cache are computed."""
    pts = pts.rename(columns={"lat": "lat_r", "lon": "lon_r"})
    if cache.exists():
        old = pd.read_parquet(cache)
        todo = pts.merge(old[["lat_r", "lon_r"]], how="left", on=["lat_r", "lon_r"], indicator=True)
        todo = todo.loc[todo["_merge"] == "left_only", ["lat_r", "lon_r"]]
    else:
        old, todo = pd.DataFrame(), pts
    log(f"  from cache {len(pts) - len(todo)}, computing {len(todo)}")
    if len(todo):
        new = pd.DataFrame(_loc_rows(list(todo.itertuples(index=False, name=None)), log, chunk))
        old = pd.concat([old, new], ignore_index=True)
        old.to_parquet(cache, index=False)
    return pts.merge(old, on=["lat_r", "lon_r"], how="left")


def build_features(log=print) -> pd.DataFrame:
    with db.session() as con:
        raw = pd.read_sql_query("SELECT * FROM listings", con)
    raw = normalize_labels(pd.concat([raw, load_extra(log)], ignore_index=True))
    raw, fixed = fix_unit_prices(raw)
    log(f"land prices quoted per m2 or per are, corrected: {fixed}")
    raw = add_flags(raw)
    raw, xstats = merge_extracted(raw, load_extracted())
    log(f"description attributes: {xstats}")
    df, stats = clean(raw)
    log(f"cleaning: {stats}")
    n = len(df)
    df = _drop_cross_portal(df)
    log(f"cross-portal duplicates dropped: {n - len(df)}")
    df, moved = refine_to_village(df)
    log(f"listings moved to their village point: {moved} of {len(df)}")
    df, named = refine_to_name(df)
    log(f"listings moved to the estate, street or village they name: {named}")
    df["place_key"] = place_keys(df)
    log(f"ads with a recognised estate or building name: {int(df['place_key'].notna().sum())}")
    df = fill_city_centers(df)
    znt = znt_training_rows(df)
    log(f"Jakarta ZNT training rows: {len(znt)}")
    df = defaults_for_rows(pd.concat([df, znt], ignore_index=True))

    # Sort by ~0.1 degree cell so the same raster tiles are used consecutively (cache).
    pts = df[["lat", "lon"]].round(4).drop_duplicates()
    pts = pts.iloc[np.lexsort((pts["lon"], pts["lat"], (pts["lon"] * 10).round(), (pts["lat"] * 10).round()))]
    log(f"computing location features for {len(pts)} unique points")
    loc = _location_table(pts, log)
    log("computing hazards and nuisances for the same points")
    loc = loc.merge(_location_table(pts, log, RISK_CACHE, _risk_chunk), on=["lat_r", "lon_r"], how="left")
    df["lat_r"], df["lon_r"] = df["lat"].round(4), df["lon"].round(4)
    df = df.merge(loc, on=["lat_r", "lon_r"], how="left").drop(columns=["lat_r", "lon_r"])

    # ZNT rows must not see their own zone value as a feature (it is their label).
    df.loc[df["source"] == "znt", ["znt_point", "znt_area_med"]] = np.nan

    ctx = pd.DataFrame([
        context_features(r.lat, r.lon, r.province, r.city, r.city_lat, r.city_lon)
        for r in df.itertuples(index=False)
    ])
    df = pd.concat([df, ctx], axis=1)
    df["posted_year"] = pd.to_datetime(df["posted_at"], format="ISO8601", errors="coerce", utc=True).dt.year
    df.to_parquet(FEATURES_PARQUET, index=False)
    return df
