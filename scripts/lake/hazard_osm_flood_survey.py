"""Neighbourhoods (RW/RT) that community surveys marked as flood prone or not, from the local OpenStreetMap extract.

Input : data/reference/indonesia-latest.osm.pbf (Geofabrik, ODbL, (c) OpenStreetMap contributors)
Output: data/reference/flood_survey.parquet  columns: flood_prone (bool), depth_cm, admin_level, wkb
"""
import re

import osmium
import pandas as pd

from hargawajar.config import DATA


def depth(v):
    n = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v or "")]
    return max(n) if n and max(n) <= 1000 else None


def main() -> None:
    wkb, rows = osmium.geom.WKBFactory(), []
    keep = osmium.filter.KeyFilter("flood_prone")
    for o in osmium.FileProcessor(str(DATA / "reference" / "indonesia-latest.osm.pbf")).with_areas(keep).with_filter(keep):
        if o.is_area() and o.tags.get("boundary") == "administrative" and o.tags["flood_prone"] in ("yes", "no"):
            try:
                g = wkb.create_multipolygon(o)
            except RuntimeError:                      # broken outline in OSM
                continue
            rows.append({"flood_prone": o.tags["flood_prone"] == "yes", "depth_cm": depth(o.tags.get("flood_depth")),
                         "admin_level": o.tags.get("admin_level"), "wkb": bytes.fromhex(g)})
    d = pd.DataFrame(rows)
    d.to_parquet(DATA / "reference" / "flood_survey.parquet", index=False)
    print(len(d), d["flood_prone"].value_counts().to_dict())


if __name__ == "__main__":
    main()
