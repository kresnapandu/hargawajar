"""Hazards and nuisances at a location: flood, landslide, earthquake, volcano, tsunami, sinking ground,
and closeness to power lines, landfills, cemeteries, railways, airports, industry and quarries.

Everything is read from local files (data/lake/hazard_terrain and data/lake/overture, see SOURCE.md there).
`build()` prepares the point index once; `risk_table()` works on many points, `risk_features()` on one.

Limits worth knowing: the river maps cover rivers draining more than about 500 km2 and assume no flood defences,
so street flooding from rain and small streams is NOT in them. Neighbourhood surveys in OpenStreetMap (`flood_survey`: 1 flood
prone, 0 not, missing = not surveyed) fill that gap for most of Jakarta, Bekasi and Semarang; elsewhere low ground beside a
waterway is the only hint.
"""
from __future__ import annotations

import glob
import math
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from ..config import DATA

HAZARD = DATA / "lake" / "hazard_terrain"
OVERTURE = DATA / "lake" / "overture"
INDEX = DATA / "reference" / "risk_index.npz"
SURVEY = DATA / "reference" / "flood_survey.parquet"   # scripts/lake/hazard_osm_flood_survey.py
RADIUS_M = 500.0
MAX_KM = 20.0                    # distances are capped: farther away makes no difference
VLM_CELL = 0.005                 # degrees (~550 m), grid of the Java InSAR points
TSUNAMI_REACH_KM = 3.0

NEAR = {"powerline": "power lines", "landfill": "landfill", "cemetery": "cemetery", "rail": "railway",
        "airport": "airport", "industry": "industrial area", "quarry": "quarry", "waterway": "river or canal",
        "coast": "coast"}
HAZARD_NAMES = ["flood_river_m", "flood_river_often", "flood_coast_m", "flood_coast_2050", "wet_share", "elevation_m",
                "above_low_ground_m", "slope_deg", "landslide_class", "quake_pga", "volcano_km", "tsunami_m", "sinking_cm_yr",
                "flood_survey", "flood_survey_cm"]
FEATURE_NAMES = HAZARD_NAMES + [f"dist_{k}_km" for k in NEAR]
# None of these feed the price model: they do not make it more accurate (scripts/ablate_risk.py). Asking prices hardly react
# to flood risk (scripts/risk_effect.py), so it is deducted separately. Power lines and industry do lower asking prices by
# 3-4%, but nearby ads already carry that into the estimate, so they are shown without a deduction.

# Share taken off the market estimate. SEVERE uses the study's own 95% interval; the FLOODPLAIN range is our assumption
# (from nothing up to the severe value), because the 37 studies disagree widely.
SEVERE = {"share": 0.122, "low": 0.037, "high": 0.205, "source":
          "12.2% (3.7-20.5%) lower prices at high disaster risk, 15,758 properties in Greater Jakarta: "
          "https://jppipa.unram.ac.id/index.php/jppipa/article/view/12717"}
FLOODPLAIN = {"share": 0.046, "low": 0.0, "high": 0.122, "source":
              "4.6% lower prices in 100-year river floodplains, 37 studies worldwide (Beltran et al. 2018): "
              "https://eprints.lse.ac.uk/86458"}
DEDUCTIBLE = ("Local flooding", "River flood", "Coastal flood", "Sinking ground", "Landslide", "Tsunami")


# ---------------------------------------------------------------- one-time index

def _xyz(lat, lon) -> np.ndarray:
    """Unit-sphere coordinates in km, so that a KD-tree gives real distances anywhere."""
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return 6371.0 * np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def _distinct(xy: np.ndarray) -> np.ndarray:
    """Unique (lon, lat) points at 4 decimals. Packed into one integer: far faster than np.unique(axis=0)."""
    k = np.round(np.asarray(xy, float) * 1e4).astype(np.int64)
    k = np.unique((k[:, 1] + 2_000_000) * 10_000_000 + k[:, 0] + 2_000_000)
    return np.column_stack([k % 10_000_000 - 2_000_000, k // 10_000_000 - 2_000_000]) / 1e4


def _vertices(geoms, step_deg=0.001) -> np.ndarray:
    """Points every ~110 m along lines and outlines (polygons also get an inner point); (lat, lon)."""
    import shapely

    g = np.asarray(geoms, dtype=object)
    g = g[~shapely.is_missing(g)]
    dim = shapely.get_dimensions(g)
    parts = [shapely.get_coordinates(g[dim == 0])]
    if (dim > 0).any():
        parts.append(shapely.get_coordinates(shapely.segmentize(g[dim > 0], step_deg)))
        parts.append(shapely.get_coordinates(shapely.point_on_surface(g[dim > 0])))
    return _distinct(np.concatenate(parts))


def _coarse(latlon: np.ndarray) -> np.ndarray:
    return _distinct(np.round(latlon[:, ::-1].astype(float), 3))[:, ::-1].astype(np.float32)


def _overture(theme: str, wanted: dict[str, tuple]) -> dict[str, np.ndarray]:
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    import shapely

    found: dict[str, list] = {k: [] for k in wanted}
    for f in sorted(glob.glob(str(OVERTURE / theme / "*.parquet"))):
        t = pq.read_table(f, columns=["subtype", "class", "geometry"])
        for name, (field, values) in wanted.items():
            sub = t.filter(pc.is_in(t[field], value_set=pa.array(values)))
            if len(sub):
                found[name].append(_vertices(shapely.from_wkb(sub["geometry"].to_numpy(zero_copy_only=False))))
    return {k: _distinct(np.concatenate(v))[:, ::-1].astype(np.float32) for k, v in found.items() if v}


def _java_motion() -> dict[str, np.ndarray]:
    d = pd.read_csv(HAZARD / "subsidence_java_vlm" / "Java_VLM_EW.csv", usecols=[0, 1, 2], dtype=np.float32)
    d.columns = ["lon", "lat", "vlm"]
    i, j = np.floor(d["lat"] / VLM_CELL).astype(int), np.floor(d["lon"] / VLM_CELL).astype(int)
    g = d.groupby([i.rename("i"), j.rename("j")])["vlm"].median().reset_index()
    return {"vlm_lat": ((g["i"] + .5) * VLM_CELL).to_numpy(np.float32), "vlm_lon": ((g["j"] + .5) * VLM_CELL).to_numpy(np.float32),
            "vlm": g["vlm"].to_numpy(np.float32)}


def _coast() -> np.ndarray:
    import geopandas as gpd

    zip_path = (HAZARD / "coastline_gshhg" / "gshhg-shp-2.3.7.zip").as_posix()
    g = gpd.read_file(f"/vsizip/{zip_path}/GSHHS_shp/f/GSHHS_f_L1.shp", bbox=(94, -12, 142, 7), columns=[])
    import shapely
    xy = _distinct(shapely.get_coordinates(shapely.segmentize(shapely.boundary(g.geometry.values), 0.002)))
    keep = (xy[:, 0] > 94) & (xy[:, 0] < 142) & (xy[:, 1] > -12) & (xy[:, 1] < 7)
    return xy[keep][:, ::-1].astype(np.float32)


def build(log=print) -> None:
    out = {}
    out.update(_overture("base/infrastructure", {
        "powerline": ("class", ["power_tower", "power_line"]),
        "airport": ("class", ["runway", "airstrip", "military_airport", "international_airport", "regional_airport"])}))
    log("infrastructure done")
    out.update(_overture("base/land_use", {
        "landfill": ("class", ["landfill"]), "cemetery": ("class", ["cemetery", "grave_yard"]),
        "industry": ("class", ["industrial"]), "quarry": ("class", ["quarry"])}))
    out.update(_overture("base/water", {"waterway": ("class", ["river", "canal"])}))
    # Rivers alone are over 10 million points: a ~110 m grid keeps the search light.
    out["waterway"] = _coarse(out["waterway"])
    log("land use and water done")
    out.update(_overture("transportation/segment", {"rail": ("subtype", ["rail"])}))
    out["coast"] = _coast()
    log("railways and coast done")
    out.update(_java_motion())
    v = pd.read_csv(HAZARD / "gvp_volcanoes" / "Smithsonian_VOTW_Holocene_Volcanoes.csv", low_memory=False)
    out["volcano"] = v.loc[v["Last_Eruption_Year"] >= 1900, ["Latitude", "Longitude"]].to_numpy(np.float32)
    t = pd.read_csv(HAZARD / "tsunami_ptha_2017" / "globalPTHA.txt", sep=";", usecols=["ari500", "POINT_X", "POINT_Y"])
    t["POINT_X"] = (t["POINT_X"] + 180) % 360 - 180
    t = t[t["POINT_X"].between(93, 143) & t["POINT_Y"].between(-13, 8)]
    out["tsunami"], out["tsunami_runup"] = t[["POINT_Y", "POINT_X"]].to_numpy(np.float32), t["ari500"].to_numpy(np.float32)
    empty = [k for k in [*NEAR, "volcano", "tsunami", "vlm"] if not len(out.get(k, ()))]
    if empty:
        raise RuntimeError(f"no points found for {empty}")
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(INDEX, **out)
    log({k: len(a) for k, a in out.items()})


@lru_cache(maxsize=1)
def _index():
    if not INDEX.exists():
        return None
    z = np.load(INDEX)
    trees = {k: cKDTree(_xyz(z[k][:, 0], z[k][:, 1])) for k in [*NEAR, "volcano", "tsunami"] if k in z}
    trees["vlm"] = cKDTree(_xyz(z["vlm_lat"], z["vlm_lon"]))
    return trees, z["vlm"], z["tsunami_runup"]


# ---------------------------------------------------------------- rasters

@lru_cache(maxsize=48)
def _open(path: str):
    import rasterio
    return rasterio.open(path)


@lru_cache(maxsize=1)
def _river_tiles() -> dict[int, list[tuple]]:
    out = {}
    for rp in (10, 100):
        out[rp] = [(tuple(_open(f).bounds), f) for f in sorted(glob.glob(str(HAZARD / "jrc_glofas_flood" / f"RP{rp}" / "*_depth.tif")))]
    return out


def _window(path: str | None, lat: float, lon: float, radius_m: float) -> np.ndarray | None:
    """Cells within a square of half-width `radius_m`; None when the file or the place is missing."""
    if path is None:
        return None
    from rasterio.windows import Window

    ds = _open(path)
    row, col = ds.index(lon, lat)
    if not (0 <= row < ds.height and 0 <= col < ds.width):
        return None
    ry = int(radius_m / (abs(ds.transform.e) * 111_320.0))
    rx = int(radius_m / (ds.transform.a * 111_320.0 * max(0.2, math.cos(math.radians(lat)))))
    r0, c0 = max(0, row - ry), max(0, col - rx)
    a = ds.read(1, window=Window(c0, r0, min(ds.width, col + rx + 1) - c0, min(ds.height, row + ry + 1) - r0)).astype(np.float32)
    if ds.nodata is not None:
        a[a == np.float32(ds.nodata)] = np.nan
    return a


def _exists(path) -> str | None:
    return str(path) if path.exists() else None


@lru_cache(maxsize=4096)
def _tile_name(kind: str, lat_i: int, lon_i: int) -> str | None:
    ns = lambda v: f"{'N' if v >= 0 else 'S'}{abs(v):02d}"
    if kind == "dem":
        return _exists(HAZARD / "copdem_glo30" / f"Copernicus_DSM_COG_10_{ns(lat_i)}_00_E{lon_i:03d}_00_DEM.tif")
    return _exists(HAZARD / "jrc_gsw" / "occurrence" / f"occurrence_{lon_i}E_{abs(lat_i)}{'N' if lat_i >= 0 else 'S'}v1_4_2021.tif")


def _coast_file(year: int, rp: int) -> str | None:
    f = HAZARD / "deltares_coastal_floods" / f"GFM_global_MERITDEM90m_{year}slr_rp{rp:04d}_masked.nc"
    return f'NETCDF:"{f.as_posix()}":inun' if f.exists() else None


def _terrain(lat: float, lon: float) -> tuple[float, float, float]:
    a = _window(_tile_name("dem", math.floor(lat), math.floor(lon)), lat, lon, RADIUS_M)
    if a is None or a.size < 9:
        return (math.nan,) * 3
    r, c = a.shape[0] // 2, a.shape[1] // 2
    here = float(np.median(a[max(0, r - 1):r + 2, max(0, c - 1):c + 2]))
    # Slope from 3x3 block means: the 30 m surface model includes roofs and trees, which would look like slopes.
    h, w = a.shape[0] // 3 * 3, a.shape[1] // 3 * 3
    b = a[:h, :w].reshape(h // 3, 3, w // 3, 3).mean((1, 3))
    gy, gx = np.gradient(b, 92.0) if min(b.shape) >= 2 else (np.zeros(1), np.zeros(1))
    return here, here - float(np.percentile(a, 5)), float(np.degrees(np.arctan(np.median(np.hypot(gx, gy)))))


def _flood(path: str | None, lat, lon) -> tuple[float, float]:
    """(mean depth in m, flooded share) of the cells around the point; dry and unmapped land count as 0."""
    a = _window(path, lat, lon, RADIUS_M)
    if a is None or not a.size:
        return math.nan, math.nan
    a = np.nan_to_num(np.clip(a, 0, 10))
    return float(a.mean()), float((a > 0.1).mean())


def _rasters(lat: float, lon: float) -> dict[str, float]:
    river = {rp: next((f for b, f in tiles if b[0] <= lon < b[2] and b[1] <= lat < b[3]), None)
             for rp, tiles in _river_tiles().items()}
    elev, above, slope = _terrain(lat, lon)
    wet = _window(_tile_name("water", math.ceil(lat / 10) * 10, math.floor(lon / 10) * 10), lat, lon, RADIUS_M)
    slide = _window(_exists(HAZARD / "nasa_landslide_susceptibility" / "global-landslide-susceptibility-map-2-27-23.tif"), lat, lon, 1.0)
    pga = _window(_exists(HAZARD / "gem_seismic_hazard" / "extracted" / "v2023_1_pga_475_rock_3min.tif"), lat, lon, 1.0)
    sink = _window(_exists(HAZARD / "subsidence_davydzenka2024" / "ds03_IDN.tif"), lat, lon, 1.0)
    one = lambda a: float(a.flat[0]) if a is not None and a.size and np.isfinite(a.flat[0]) and abs(a.flat[0]) < 1e6 else math.nan
    return {
        "flood_river_m": _flood(river.get(100), lat, lon)[0], "flood_river_often": _flood(river.get(10), lat, lon)[1],
        "flood_coast_m": _flood(_coast_file(2018, 100), lat, lon)[0],
        "flood_coast_2050": _flood(_coast_file(2050, 10), lat, lon)[1],
        # Wet in 1-60% of the satellite images: land that is under water now and then, not a lake or the sea.
        "wet_share": float(((wet > 0) & (wet <= 60)).mean()) if wet is not None else math.nan,
        "elevation_m": elev, "above_low_ground_m": above, "slope_deg": slope,
        "landslide_class": one(slide), "quake_pga": one(pga),
        "sinking_cm_yr": one(sink) / 10.0,           # model map, mm/year; replaced by measurements on Java
    }


@lru_cache(maxsize=1)
def _survey():
    if not SURVEY.exists():
        return None
    import shapely

    d = pd.read_parquet(SURVEY)
    g = shapely.from_wkb(d["wkb"].tolist())
    return shapely.STRtree(g), shapely.area(g), d["flood_prone"].to_numpy(float), d["depth_cm"].to_numpy(float)


def _surveyed(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Answer of the smallest surveyed neighbourhood that contains each point, and its flood depth (cm)."""
    prone, depth = np.full(len(lat), np.nan), np.full(len(lat), np.nan)
    if _survey() is None:
        return prone, depth
    import shapely

    tree, size, yes, cm = _survey()
    pt, area = tree.query(shapely.points(lon, lat), "within")
    order = np.argsort(-size[area])                  # the smallest area is written last, so it wins
    prone[pt[order]], depth[pt[order]] = yes[area[order]], cm[area[order]]
    return prone, np.where(prone == 1, depth, np.nan)


# ---------------------------------------------------------------- public functions

def risk_table(lat, lon) -> pd.DataFrame:
    lat, lon = np.atleast_1d(np.asarray(lat, float)), np.atleast_1d(np.asarray(lon, float))
    ix = _index()
    if ix is None:
        return pd.DataFrame(np.nan, index=range(len(lat)), columns=FEATURE_NAMES)
    d = pd.DataFrame([_rasters(a, o) for a, o in zip(lat, lon)])
    trees, vlm, runup = ix
    q = _xyz(lat, lon)
    for k in NEAR:
        d[f"dist_{k}_km"] = np.minimum(trees[k].query(q)[0], MAX_KM) if k in trees else np.nan
    d["volcano_km"] = np.minimum(trees["volcano"].query(q)[0], 200.0)
    far, i = trees["tsunami"].query(q)
    reach = (d["dist_coast_km"] <= TSUNAMI_REACH_KM) & (far < 100)
    d["tsunami_m"] = np.where(reach, np.clip(runup[i] - d["elevation_m"].fillna(0).clip(lower=0), 0, None), 0.0)
    far, i = trees["vlm"].query(q)
    d["sinking_cm_yr"] = np.where(far < 1.0, -vlm[i], d["sinking_cm_yr"])
    d["flood_survey"], d["flood_survey_cm"] = _surveyed(lat, lon)
    return d[FEATURE_NAMES].astype(float)


@lru_cache(maxsize=4096)
def _one(lat: float, lon: float) -> tuple:
    return tuple(risk_table([lat], [lon]).iloc[0])


def risk_features(lat: float, lon: float) -> dict[str, float]:
    return dict(zip(FEATURE_NAMES, _one(round(lat, 5), round(lon, 5))))


def risk_report(f: dict[str, float]) -> list[dict]:
    """Plain-language risk levels for one location, highest first. `f` holds the values of FEATURE_NAMES."""
    v = lambda k: math.nan if f.get(k) is None else float(f[k])
    out = []

    def add(name, value, high, medium, text, below=False):
        """`below=True`: smaller values are worse (distances)."""
        if math.isnan(value):
            return
        hit = (lambda t: value <= t) if below else (lambda t: value >= t)
        out.append({"name": name, "level": "high" if hit(high) else "medium" if hit(medium) else "low", "detail": text})

    if v("flood_survey") in (0, 1):
        cm, prone = v("flood_survey_cm"), v("flood_survey") == 1
        out.append({"name": "Local flooding", "level": "low" if not prone else "high" if cm >= 100 else "medium",
                    "detail": ("a neighbourhood survey marks this area as flood prone" + (f", up to {cm:.0f} cm deep" if cm > 0 else ""))
                    if prone else "a neighbourhood survey marks this area as not flood prone"})
    depth, often = v("flood_river_m"), v("flood_river_often")
    surveyed_dry = v("flood_survey") == 0
    low_by_water = v("dist_waterway_km") <= 0.2 and v("above_low_ground_m") < 3 and not surveyed_dry
    if not math.isnan(depth):
        level = "high" if depth > 0.5 or often > 0.3 else "medium" if depth > 0.05 or low_by_water else "low"
        if surveyed_dry and level == "high":         # the river map ignores embankments; the survey does not
            level = "medium"
        out.append({"name": "River flood", "level": level, "detail":
                    f"about {depth:.1f} m of water on average within 500 m in a 100-year flood" if depth > 0.05 else
                    "low ground next to a river or canal; small waterways are not covered by the flood map" if low_by_water else
                    "outside the mapped flood zones of large rivers; street flooding from rain is not mapped"})
    coast, later = v("flood_coast_m"), v("flood_coast_2050")
    add("Coastal flood", max(coast, 0.6 * (later > 0.3)), 0.5, 0.05,
        f"{coast:.1f} m on average within 500 m in a 100-year storm tide; {later:.0%} of the area floods every 10 years by 2050")
    add("Sinking ground", v("sinking_cm_yr"), 3, 1.5, f"the ground sinks about {max(v('sinking_cm_yr'), 0):.1f} cm a year")
    add("Landslide", v("landslide_class") + (v("slope_deg") > 8), 5, 4,
        f"susceptibility class {v('landslide_class'):.0f} of 5, slope about {v('slope_deg'):.0f} degrees")
    add("Earthquake", v("quake_pga"), 0.4, 0.25, f"possible shaking of {v('quake_pga'):.2f} g (10% chance in 50 years)")
    add("Volcano", v("volcano_km"), 10, 25, f"{v('volcano_km'):.0f} km from a volcano that erupted since 1900", below=True)
    add("Tsunami", v("tsunami_m"), 2, 0.1, f"a 500-year tsunami could rise {v('tsunami_m'):.1f} m above this ground"
        if v("tsunami_m") > 0 else "more than 3 km from the coast, or above the expected run-up")
    for k, name, high, medium in (("powerline", "Power lines", .05, .15), ("landfill", "Landfill", 1, 3), ("cemetery", "Cemetery", .05, .15),
                                  ("rail", "Railway noise", .05, .15), ("airport", "Airport noise", 2, 4),
                                  ("industry", "Industrial area", .1, .4), ("quarry", "Quarry", .3, 1)):
        d = v(f"dist_{k}_km")
        add(name, d, high, medium, f"{NEAR[k]} {d * 1000:.0f} m away" if d < 1 else f"{NEAR[k]} {d:.0f} km away"
            if d < MAX_KM else f"no {NEAR[k]} within {MAX_KM:.0f} km", below=True)
    # Low ground beside a small waterway is only a hint, and a survey that says "dry" outweighs the river map.
    for x in out:
        x["deducted"] = x["name"] in DEDUCTIBLE and (x["level"] == "high" or (
            x["level"] == "medium" and ((x["name"] == "Local flooding") or x["name"] == "Coastal flood"
                                        or (x["name"] == "River flood" and depth > 0.05 and not surveyed_dry))))
    return sorted(out, key=lambda r: ("high", "medium", "low").index(r["level"]))


def risk_deduction(report: list[dict]) -> dict:
    """Share to take off the market estimate. The worst hazard counts once: the studies measure overall risk, not a sum."""
    hit = [x for x in report if x["deducted"]]
    rule = SEVERE if any(x["level"] == "high" for x in hit) else FLOODPLAIN if hit else None
    return {**(rule or {"share": 0.0, "low": 0.0, "high": 0.0, "source": ""}), "because": [x["name"] for x in hit]}


if __name__ == "__main__":
    build()
