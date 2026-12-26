"""Build village_points.parquet (+ polygon GeoParquet) from cahyadsn/wilayah_boundaries.

Source polygons: boundaries/cahyadsn_wilayah_boundaries/db/kel/**.sql (MySQL INSERT dumps,
path = JSON [[[lat,lng],...]] ), keyed by Kepmendagri 300.2.2-2430/2025 codes.
Names for parent levels come from wilayah_codes/cahyadsn_wilayah/db/wilayah.sql.
Outputs (rebuilt each run; inputs are never modified):
  village_points.parquet   one row per village, no geometry
  village_polygons.parquet    GeoParquet, same keys + geometry (EPSG:4326)
  wilayah_codes/village_codes_2025.csv   flat code,name,level table
"""
import json
import re
import sys

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

from admin_public_common import LAKE

ROW = re.compile(r"\('(\d\d(?:\.\d\d){2}\.\d{4})','((?:[^'\\]|\\.|'')*)',\s*(-?[\d.]+|NULL)\s*,\s*(-?[\d.]+|NULL)\s*,\s*'(\[.*?\])'\)\s*[,;]", re.S)
CODE = re.compile(r"\('(\d\d(?:\.\d\d){0,2}(?:\.\d{4})?)','((?:[^'\\]|\\.|'')*)'\)")


def unq(s: str) -> str:
    return s.replace("\\'", "'").replace("''", "'").strip()


def depth(x) -> int:
    d = 0
    while isinstance(x, list):
        x, d = (x[0] if x else None), d + 1
    return d


def rings_to_geom(rings):
    """Rings are [lat,lng] lists. A ring inside an earlier (larger) part is a hole, else a new part."""
    polys = []
    for r in rings:
        if len(r) >= 3:
            p = Polygon([(c[1], c[0]) for c in r])
            if not p.is_valid:
                p = shapely.make_valid(p)
            if not p.is_empty:
                polys.append(p)
    polys.sort(key=lambda p: -p.area)
    out = None
    for p in polys:
        if out is None:
            out = p
        elif out.contains(p.representative_point()) and out.buffer(0).contains(p):
            out = out.difference(p)
        else:
            out = unary_union([out, p])
    return out


def to_geom(path: str):
    j = json.loads(path)
    d = depth(j)
    if d == 3:
        return rings_to_geom(j)
    if d == 4:
        return unary_union([g for g in (rings_to_geom(p) for p in j) if g is not None])
    if d == 2:
        return rings_to_geom([j])
    return None


def main() -> None:
    codes = {}
    txt = (LAKE / "wilayah_codes/cahyadsn_wilayah/db/wilayah.sql").read_text("utf-8")
    for k, n in CODE.findall(txt):
        codes[k] = unq(n)
    lvl = {2: "province", 5: "city", 8: "district", 13: "village"}
    ct = pd.DataFrame([(k, v, lvl[len(k)]) for k, v in codes.items()], columns=["code", "name", "level"])
    ct.to_csv(LAKE / "wilayah_codes/village_codes_2025.csv", index=False, encoding="utf-8")
    print("code table:", ct.level.value_counts().to_dict())

    rows, bad = {}, 0
    files = sorted((LAKE / "boundaries/cahyadsn_wilayah_boundaries/db/kel").rglob("*.sql"))
    for i, f in enumerate(files):
        for code, name, lat, lng, path in ROW.findall(f.read_text("utf-8")):
            try:
                g = to_geom(path)
            except Exception as e:
                g = None
            if g is None or g.is_empty:
                bad += 1
                continue
            rows[code] = (code, unq(name), g, None if lat == "NULL" else float(lat), None if lng == "NULL" else float(lng))
        if i % 50 == 0:
            print(f"  {i}/{len(files)} files, {len(rows)} villages", flush=True)
    print("parsed", len(rows), "villages; unparseable geometry:", bad)

    df = pd.DataFrame(list(rows.values()), columns=["village_code", "name_src", "geometry", "src_lat", "src_lon"])
    gdf = gpd.GeoDataFrame(df, geometry="geometry", crs=4326)
    gdf["geometry"] = gdf.geometry.make_valid()
    gdf["province_code"] = gdf.village_code.str[:2]
    gdf["city_code"] = gdf.village_code.str[:5]
    gdf["district_code"] = gdf.village_code.str[:8]
    gdf["province"] = gdf.province_code.map(codes)
    gdf["city"] = gdf.city_code.map(codes)
    gdf["district"] = gdf.district_code.map(codes)
    gdf["village"] = gdf.village_code.map(codes).fillna(gdf.name_src)
    gdf["in_code_table"] = gdf.village_code.isin(codes)
    # 4th block of the code: 1xxx = urban village, 2xxx = rural village
    gdf["kind"] = gdf.village_code.str[9].map({"1": "urban_village", "2": "rural_village"}).fillna("other")
    ea = gdf.geometry.to_crs("ESRI:54034")  # World Cylindrical Equal Area
    gdf["area_km2"] = ea.area / 1e6
    cen = ea.centroid.to_crs(4326)
    gdf["centroid_lat"], gdf["centroid_lon"] = cen.y, cen.x
    rp = gdf.geometry.representative_point()  # guaranteed inside the polygon
    gdf["inside_lat"], gdf["inside_lon"] = rp.y, rp.x
    gdf["code_note"] = "code = Kemendagri (Kepmendagri 300.2.2-2430/2025); not BPS"
    cols = ["province_code", "province", "city_code", "city", "district_code", "district", "village_code",
            "village", "kind", "centroid_lat", "centroid_lon", "inside_lat", "inside_lon",
            "area_km2", "src_lat", "src_lon", "in_code_table"]
    gdf = gdf.sort_values("village_code").reset_index(drop=True)
    pd.DataFrame(gdf[cols]).to_parquet(LAKE / "village_points.parquet", index=False)
    gdf[cols + ["geometry"]].to_parquet(LAKE / "village_polygons.parquet", index=False)
    n_code = int((ct.level == "village").sum())
    print(f"villages with polygon: {len(gdf)} / {n_code} in code table; "
          f"district covered: {gdf.district_code.nunique()} / {(ct.level == 'district').sum()}; "
          f"cities/regencies: {gdf.city_code.nunique()}; prov: {gdf.province_code.nunique()}")
    print("not in code table:", int((~gdf.in_code_table).sum()),
          "| code-table villages without polygon:", n_code - int(gdf.in_code_table.sum()))


if __name__ == "__main__":
    sys.exit(main())
