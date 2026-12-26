"""Export public Jakarta Satu (Pemprov DKI) ArcGIS layers: RDTR 2022 zoning + planned structure.

ATR/BPN GISTARU itself is token-secured (services list is empty for anonymous users), so the only
openly queryable zoning found is DKI Jakarta's own portal, whose items are shared access=public.
Resumable: each layer is paged by OBJECTID into pages/<n>.geojson; finished pages are skipped.
"""
import json
import sys

from admin_public_common import LAKE, get

OUT = LAKE / "zoning" / "jakartasatu"
BASE = "https://jakartasatu.jakarta.go.id/server/rest/services/"
SERVICES = {
    "rdtr2022_pola_ruang": "Rencana_Pola_Ruang_RDTR_2022/FeatureServer",
    "rencana_struktur_ruang": "Rencana_Struktur_Ruang/FeatureServer",
}
PAGE = 1000


def export(name: str, svc: str) -> None:
    meta = get(BASE + svc + "?f=json").json()
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "service.json").write_text(json.dumps(meta, indent=1), "utf-8")
    for lyr in meta.get("layers", []):
        lid, lname = lyr["id"], lyr["name"].replace("/", "_").replace(" ", "_")
        url = f"{BASE}{svc}/{lid}"
        info = get(url + "?f=json").json()
        ld = d / f"{lid}_{lname}"
        (ld / "pages").mkdir(parents=True, exist_ok=True)
        (ld / "layer.json").write_text(json.dumps(info, indent=1), "utf-8")
        ids = get(url + "/query", params={"where": "1=1", "returnIdsOnly": "true", "f": "json"}).json()
        oids = sorted(ids.get("objectIds") or [])
        fld = ids.get("objectIdFieldName", "OBJECTID")
        step = min(PAGE, info.get("maxRecordCount", PAGE))
        got = 0
        for i in range(0, len(oids), step):
            pf = ld / "pages" / f"{i // step:05d}.geojson"
            if not pf.exists():
                lo, hi = oids[i], oids[min(i + step, len(oids)) - 1]
                r = get(url + "/query", params={"where": f"{fld}>={lo} AND {fld}<={hi}", "outFields": "*",
                                                "outSR": 4326, "f": "geojson"}, timeout=300)
                if r.status_code in (403, 429):
                    sys.exit(f"BLOCKED {r.status_code} on {url}")
                j = r.json()
                if "features" not in j:
                    print("  bad page", i, str(j)[:200]); continue
                tmp = pf.with_suffix(".part")
                tmp.write_text(json.dumps(j), "utf-8")
                tmp.replace(pf)
            got += len(json.loads(pf.read_text("utf-8"))["features"])
        print(f"{name} layer {lid} {lyr['name']}: {got}/{len(oids)} features ({info.get('geometryType')})", flush=True)


if __name__ == "__main__":
    for n, s in SERVICES.items():
        export(n, s)
