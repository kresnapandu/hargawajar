"""Public facilities with coordinates from HDX (open files only). Resumable.

- indonesia-education-facilities : Ministry of Education school points 2015 (OCHA ROAP, CC BY)
- indonesia-health-facilities    : Ministry of Health hospitals (OCHA ROAP, CC BY)
- indonesia-healthsites          : healthsites.io export (OSM-derived, ODbL)
- hotosm_idn_*                   : HOT OSM thematic exports (ODbL), GeoPackage flavour only
"""
import json

from admin_public_common import LAKE, fetch_all, get

OUT = LAKE / "facilities"
PKGS = {
    "indonesia-education-facilities": None,
    "indonesia-health-facilities": None,
    "indonesia-healthsites": ("indonesia.csv", "indonesia.geojson"),
    "hotosm_idn_health_facilities": "gpkg",
    "hotosm_idn_education_facilities": "gpkg",
    "hotosm_idn_financial_services": "gpkg",
    "hotosm_idn_points_of_interest": "gpkg",
    "hotosm_idn_airports": "gpkg",
    "hotosm_idn_sea_ports": "gpkg",
    "hotosm_idn_railways": "gpkg",
}


def main() -> None:
    items = []
    for pkg, flt in PKGS.items():
        r = get(f"https://data.humdata.org/api/3/action/package_show?id={pkg}").json()["result"]
        d = OUT / pkg
        d.mkdir(parents=True, exist_ok=True)
        (d / "package_show.json").write_text(json.dumps(r, indent=1), "utf-8")
        for res in r["resources"]:
            fn = res["url"].rsplit("/", 1)[1]
            if flt is None or (flt == "gpkg" and "gpkg" in fn.lower()) or (isinstance(flt, tuple) and fn in flt):
                items.append((res["url"], d / fn))
    fetch_all(items, min_size=1000)


if __name__ == "__main__":
    main()
