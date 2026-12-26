"""Download Indonesian admin boundaries: HDX COD-AB, geoBoundaries, GADM 4.1. Resumable."""
import sys

from admin_public_common import LAKE, fetch_all, get

OUT = LAKE / "boundaries"


def main() -> None:
    items = []
    # HDX COD-AB (BPS 2020, ADM0-4) -- resolve resource URLs live
    r = get("https://data.humdata.org/api/3/action/package_show?id=cod-ab-idn").json()["result"]
    (OUT / "hdx_cod_ab").mkdir(parents=True, exist_ok=True)
    (OUT / "hdx_cod_ab" / "package_show.json").write_text(__import__("json").dumps(r, indent=1), "utf-8")
    for res in r["resources"]:
        if res["name"].endswith((".gdb.zip", ".xlsx")):
            items.append((res["url"], OUT / "hdx_cod_ab" / res["name"]))
    # geoBoundaries gbOpen
    meta = get("https://www.geoboundaries.org/api/current/gbOpen/IDN/ALL/")
    (OUT / "geoboundaries").mkdir(parents=True, exist_ok=True)
    (OUT / "geoboundaries" / "api_meta.json").write_text(meta.text, "utf-8")
    for d in meta.json():
        items.append((d["staticDownloadLink"], OUT / "geoboundaries" / d["staticDownloadLink"].rsplit("/", 1)[1]))
    # GADM 4.1 (NON-COMMERCIAL licence)
    # The 468 MB gpkg comes down at ~15 kB/s from this machine, so take the per-level GeoJSON
    # zips (same content, ~12 MB total). Pass --gadm-gpkg to also fetch the gpkg.
    for lvl in range(5):
        items.append((f"https://geodata.ucdavis.edu/gadm/gadm4.1/json/gadm41_IDN_{lvl}.json.zip",
                      OUT / "gadm41" / f"gadm41_IDN_{lvl}.json.zip"))
    if "--gadm-gpkg" in sys.argv:
        items.append(("https://geodata.ucdavis.edu/gadm/gadm4.1/gpkg/gadm41_IDN.gpkg", OUT / "gadm41" / "gadm41_IDN.gpkg"))
    fetch_all(items, min_size=10_000)


if __name__ == "__main__":
    main()
