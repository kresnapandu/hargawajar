"""Transport reference data. Resumable.

- GTFS: every Indonesian feed in the MobilityData catalog (no key needed). Tries the producer's
  direct URL first, then MobilityData's public "latest" mirror on GCS.
- OurAirports airports/runways/navaids/countries/regions CSV (public domain).
- NGA World Port Index (Pub 150) CSV (US Government work, public domain).
"""
import json

from admin_public_common import LAKE, download, fetch_all, get

OUT = LAKE / "transport"
# ModaHub (unofficial aggregator): robots.txt says "Bulk copying of the data is not allowed" and its
# terms ask to contact team for bulk data. Feeds produced there (and their MobilityData mirror
# copies) are NOT downloaded; ask the owner first.
TERMS_HOLD = ("modahub.petakpeta.com",)
CAT = "https://raw.githubusercontent.com/MobilityData/mobility-database-catalogs/main/"


def gtfs() -> None:
    tree = get("https://api.github.com/repos/MobilityData/mobility-database-catalogs/git/trees/main?recursive=1").json()
    paths = [x["path"] for x in tree["tree"] if x["path"].rsplit("/", 1)[-1].startswith("id-") and x["path"].endswith(".json")]
    d = OUT / "gtfs"
    (d / "catalog").mkdir(parents=True, exist_ok=True)
    for p in paths:
        name = p.rsplit("/", 1)[1]
        meta = get(CAT + p).json()
        (d / "catalog" / name).write_text(json.dumps(meta, indent=1), "utf-8")
        dest = d / name.replace(".json", ".zip")
        st = "none"
        for key in ("direct_download", "latest"):
            url = meta.get("urls", {}).get(key)
            if not url:
                continue
            if any(h in str(meta.get("urls", {}).get("direct_download")) for h in TERMS_HOLD):
                st = "SKIPPED (terms hold)"
                break
            st = download(url, dest, min_size=500)
            if st in ("ok", "exists"):
                # a GTFS feed must be a zip
                if dest.read_bytes()[:2] != b"PK":
                    dest.unlink()
                    st = "not a zip"
                    continue
                st = f"{st} ({key})"
                break
        print(f"{st:20s} {dest.stat().st_size if dest.exists() else 0:>10,d}  {name}  provider={meta.get('provider')}", flush=True)


def main() -> None:
    gtfs()
    items = [(f"https://davidmegginson.github.io/ourairports-data/{n}.csv", OUT / "ourairports" / f"{n}.csv")
             for n in ("airports", "runways", "navaids", "airport-frequencies", "countries", "regions")]
    items.append(("https://msi.nga.mil/api/publications/download?type=view&key=16920959/SFH00000/UpdatedPub150.csv",
                  OUT / "world_port_index" / "UpdatedPub150.csv"))
    # msi.nga.mil answered HTTP 503 for every path on 2026-12-14; HDX carries a CC0 mirror of the
    # WPI shapefile (older edition) and IMF PortWatch ports.
    for pkg in ("world-port-index", "ports"):
        r = get(f"https://data.humdata.org/api/3/action/package_show?id={pkg}").json()["result"]
        d = OUT / ("world_port_index" if pkg == "world-port-index" else "portwatch_ports")
        d.mkdir(parents=True, exist_ok=True)
        (d / "hdx_package_show.json").write_text(json.dumps(r, indent=1), "utf-8")
        for res in r["resources"]:
            items.append((res["url"], d / res["url"].rsplit("/", 1)[1]))
    fetch_all(items, min_size=1000)


if __name__ == "__main__":
    main()
