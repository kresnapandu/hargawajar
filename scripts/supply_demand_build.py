"""One row per district (kecamatan): yearly growth of people and of buildings, inside the real district boundary.

Usage: python scripts/supply_demand_build.py <2020 village GeoPackage of the Ministry of Home Affairs, unzipped>
Buildings: Google Open Buildings 2.5D Temporal, 2016-2023. People: WorldPop R2025A (2015-2023) and the older WorldPop
series (2010-2020), both models that partly use building maps; and official civil-registry counts of early 2020 with
people moving in and out, which do not depend on satellites. Only districts that have ads. Output: data/analysis/districts.parquet
"""
import csv
import sys
from concurrent.futures import ProcessPoolExecutor

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from rasterio.features import rasterize
from rasterio.windows import from_bounds

from hargawajar.config import DATA, FEATURES_PARQUET
from hargawajar.geo.growth import AGG, TILE_M
from hargawajar.geo.villages import norm

POP = DATA / "lake/settlement_history/worldpop"
SERIES = {f"wp_{y}": POP / f"R2025A_100m_constrained/idn_pop_{y}_CN_100m_R2025A_v1.tif" for y in (2015, 2016, 2017, 2019, 2020, 2022, 2023)} \
    | {"old_2010": POP / "ppp_100m_unconstrained_2000_2020/idn_ppp_2010_UNadj.tif", "old_2020": POP / "ppp_100m_unconstrained_2020/idn_ppp_2020_UNadj.tif"}


def ads_districts(v):
    """District code for every (city, district) name found in the ads: by name, else by the polygon that holds most ads."""
    d = pd.read_parquet(FEATURES_PARQUET, columns=["source", "city", "district", "lat", "lon", "geo_precision"])
    d = d[d.source.ne("znt") & d.district.notna()]
    key = {}
    for c, k, code in v[["city", "district", "district_code"]].drop_duplicates().itertuples(index=False):
        key.setdefault((norm(c), norm(k)), set()).add(code)
    u = d.drop_duplicates(["city", "district"])[["city", "district"]].copy()
    u["district_code"] = [next(iter(s)) if len(s := key.get((norm(c), norm(k)), ())) == 1 else None for c, k in zip(u.city, u.district)]
    miss = d.merge(u[u.district_code.isna()][["city", "district"]], on=["city", "district"])
    miss = miss[miss.geo_precision.ne("city") & miss.lat.notna()]     # a city-centre position says nothing about the district
    pts = gpd.GeoDataFrame(miss, geometry=gpd.points_from_xy(miss.lon, miss.lat), crs=4326)
    hit = gpd.sjoin(pts, v[["district_code", "geometry"]], predicate="within")
    near = hit.groupby(["city", "district"]).district_code.agg(lambda s: s.mode()[0])
    u["how"] = np.where(u.district_code.notna(), "name", "position")
    u["district_code"] = [c if isinstance(c, str) else near.get((a, b)) for c, a, b in zip(u.district_code, u.city, u.district)]
    return u


def buildings(job):
    """Per district: number of 64 m cells and the sums of presence, count and height for each year in one group of tiles."""
    tiles, epsg, v = job
    v = v.to_crs(epsg)
    n, acc = np.zeros((v.idx.max() + 1, 8)), np.zeros((v.idx.max() + 1, 3, 8))
    for x0, y0, rel in tiles:
        near = v.iloc[v.sindex.query(__import__("shapely").box(x0, y0 - TILE_M, x0 + TILE_M, y0))]
        if not len(near):
            continue
        with rasterio.open(AGG / rel) as r:
            a, tr = r.read(), r.transform
        z = rasterize(zip(near.geometry, near.idx + 1), out_shape=a.shape[1:], transform=tr, dtype="int32")
        a = a.reshape(3, 8, *a.shape[1:])
        for i in np.unique(z[z > 0]):
            m = a[:, :, z == i]
            n[i - 1] += (~np.isnan(m[0])).sum(1); acc[i - 1] += np.nansum(m, 2)
    return n, acc


def people(job):
    name, path, v = job
    out = np.zeros(v.idx.max() + 1)
    with rasterio.open(path) as r:
        for i, g in v.groupby("idx"):
            w = from_bounds(*g.total_bounds, r.transform).round_offsets().round_lengths(op="ceil")
            a = r.read(1, window=w).astype(float); a[(a < 0) | ~np.isfinite(a)] = 0
            out[i] = a[rasterize(((s, 1) for s in g.geometry), out_shape=a.shape, transform=r.window_transform(w), dtype="uint8") == 1].sum()
    return name, out


def registry(path):
    """Official counts by district, first half of 2020. Moves are for a part of the year, so only their relative size is used."""
    p = "giskemendagri.gisadmin.rekap_kel202001."
    c = ["kode_desa_spatial", "jumlah_penduduk", "jumlah_kk", "jml_datang", "jml_pindah", "lahir_2017"]
    d = pyogrio.read_dataframe(path, read_geometry=False, columns=[p + x for x in c]); d.columns = [x.split(".")[-1] for x in d.columns]
    d = d.dropna(subset=["kode_desa_spatial"]).drop_duplicates("kode_desa_spatial")
    k = d.kode_desa_spatial.astype(str).str
    d["district_code"] = k[:2] + "." + k[2:4] + "." + k[4:6]
    return d.groupby("district_code")[c[1:]].sum().add_prefix("reg_")


def main(gpkg):
    v = gpd.read_parquet(DATA / "lake/admin_public/village_polygons.parquet", columns=["city", "district", "district_code", "area_km2", "geometry"])
    names = ads_districts(v)
    print("ad districts", len(names), names.how.value_counts().to_dict(), "not placed", int(names.district_code.isna().sum()))
    v = v[v.district_code.isin(names.district_code)].copy()
    v["idx"], codes = pd.factorize(v.district_code)
    v["geometry"] = v.geometry.make_valid()
    out = pd.DataFrame({"district_code": codes, "area_km2": v.groupby("idx").area_km2.sum()})
    by = {}
    with open(AGG / "_done.csv", newline="") as fh:
        for r in csv.reader(fh):
            if len(r) >= 7 and r[1] == "ok":
                by.setdefault(int(r[3]), {})[r[0]] = (float(r[4]), float(r[5]), r[6])
    jobs = []
    shape = v[["idx", "geometry"]]
    for epsg, t in by.items():
        t = list(t.values()); c = (epsg % 100) * 6 - 183
        part = shape[shape.geometry.bounds.eval("maxx > @c - 3.3 and minx < @c + 3.3")]
        # keep only tiles that touch a district
        box = gpd.GeoSeries([__import__("shapely").box(x, y - TILE_M, x + TILE_M, y) for x, y, _ in t], crs=epsg)
        if not len(part):
            continue
        hit = np.unique(box.sindex.query(part.to_crs(epsg).geometry, predicate="intersects")[1]); t = [t[i] for i in hit]
        jobs += [(t[i::6], epsg, part) for i in range(6) if t[i::6]]
    print("tiles", sum(len(j[0]) for j in jobs), flush=True)
    n, acc = np.zeros((len(codes), 8)), np.zeros((len(codes), 3, 8))
    with ProcessPoolExecutor(7) as ex:
        pops = ex.map(people, [(k, p, shape) for k, p in SERIES.items()])
        for a, b in ex.map(buildings, jobs):
            n[:len(a)] += a; acc[:len(b)] += b
        for k, p in pops:
            out[k] = p
    cell = (TILE_M / 196) ** 2 / 1e6
    out["cover"] = n.mean(1) * cell / out.area_km2          # above 1 where source tiles overlap; everything below is a mean per cell
    for j, y in enumerate(range(2016, 2024)):
        with np.errstate(invalid="ignore", divide="ignore"):
            for i, k in enumerate(("built", "count", "volume")):
                out[f"{k}_{y}"] = acc[:, i, j] / n[:, j] * (out.area_km2 / cell if k == "count" else 1)
    out = out.merge(registry(gpkg).reset_index(), on="district_code", how="left")
    out = names.merge(out, on="district_code", how="inner")
    out.to_parquet(DATA / "analysis/districts.parquet", index=False)
    print(out.describe().T[["count", "min", "50%", "max"]].round(3).to_string())


if __name__ == "__main__":
    main(sys.argv[1])
