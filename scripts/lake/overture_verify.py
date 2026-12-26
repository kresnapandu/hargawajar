r"""Verify the local Overture extract: per-type files / rows / bytes, plus histograms.

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_verify.py
Read-only. Row counts are compared with each type's _manifest.json.
"""
import json
from pathlib import Path

import duckdb

LAKE = Path(__file__).resolve().parents[2] / "data" / "lake" / "overture"
con = duckdb.connect()
con.execute("LOAD spatial; SET geometry_always_xy=true; SET enable_progress_bar=false;")


def q(sql):
    return con.execute(sql).fetchall()


def src(theme, type_):
    return f"read_parquet('{(LAKE / theme / type_).as_posix()}/*.parquet', union_by_name=true)"


def has(rel):
    return any((LAKE / rel).glob("*.parquet"))


def show(title, rows):
    print(f"\n## {title}")
    for r in rows:
        print("  ", *r, sep=" | ")


print("theme/type | files | rows | manifest_rows | GB | parts_left")
for d in sorted(p for p in LAKE.glob("*/*") if p.is_dir() and not p.parent.name.startswith("_")):
    files = sorted(d.glob("*.parquet"))
    if not files:
        continue
    n = q(f"SELECT count(*) FROM {src(d.parent.name, d.name)}")[0][0]
    mp = d / "_manifest.json"
    mrows = sum(v["rows"] for v in json.loads(mp.read_text())["files"].values()) if mp.exists() else None
    gb = sum(f.stat().st_size for f in files) / 1e9
    print(f"{d.parent.name}/{d.name} | {len(files)} | {n:,} | {mrows:,} | {gb:.2f} | {len(list(d.glob('*.part')))}")

ID = "addresses[1].country = 'ID'"
if has("places/place"):
    s = src("places", "place")
    show("places by country (first address)", q(f"SELECT addresses[1].country, count(*) FROM {s} GROUP BY 1 ORDER BY 2 DESC LIMIT 10"))
    show("places ID: top 40 taxonomy.primary", q(f'SELECT taxonomy."primary", count(*) FROM {s} WHERE {ID} GROUP BY 1 ORDER BY 2 DESC LIMIT 40'))
    show("places within 1 km of Bundaran HI (all | confidence>=0.7)", q(
        f"""SELECT count(*), count(*) FILTER (WHERE confidence >= 0.7) FROM {s}
            WHERE bbox.xmin BETWEEN 106.80 AND 106.85 AND bbox.ymin BETWEEN -6.21 AND -6.18
              AND ST_Distance_Sphere(geometry, ST_Point(106.823, -6.195)) <= 1000"""))
if has("transportation/segment"):
    s = src("transportation", "segment")
    show("segment subtype/class", q(f"SELECT subtype, class, count(*), round(sum(ST_Length_Spheroid(geometry))/1000) km FROM {s} GROUP BY 1,2 ORDER BY 3 DESC"))
if has("buildings/building"):
    s = src("buildings", "building")
    show("building primary source", q(f"SELECT sources[1].dataset, count(*) FROM {s} GROUP BY 1 ORDER BY 2 DESC"))
    show("building attribute fill (rows, height, num_floors, class, subtype, name)", q(
        f'SELECT count(*), count(height), count(num_floors), count(class), count(subtype), count(names."primary") FROM {s}'))
if has("base/land_use"):
    s = src("base", "land_use")
    show("land_use subtype/class", q(f"SELECT subtype, class, count(*) FROM {s} GROUP BY 1,2 ORDER BY 3 DESC LIMIT 40"))
if has("divisions/division_area"):
    s = src("divisions", "division_area")
    show("division_area ID by subtype", q(f"SELECT subtype, class, count(*) FROM {s} WHERE country='ID' GROUP BY 1,2 ORDER BY 3 DESC"))
if has("addresses/address"):
    s = src("addresses", "address")
    show("address by country", q(f"SELECT country, count(*) FROM {s} GROUP BY 1 ORDER BY 2 DESC"))
else:
    print("## address: no rows for country = 'ID' in this release (see addresses/address/_manifest.json)")
