"""Discover public ArcGIS Online items about ZNT / NJOP in Indonesia and probe each layer.

Writes data/lake/gt_landvalue/_discovery/agol_candidates.json (item + layer metadata, counts).
Read-only metadata calls to the public ArcGIS sharing REST API; >=1 s between requests.
Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\gt_landvalue_agol_discover.py
"""
import json, time, sys, re
from pathlib import Path
import requests

OUT = Path(r"C:\dev\hargawajar\data\lake\gt_landvalue\_discovery\agol_candidates.json")
S = requests.Session(); S.headers["User-Agent"] = "hargawajar-research/0.1"
TERMS = ["zona nilai tanah", "ZNT", "NJOP", "nilai jual objek pajak", "harga tanah", "nilai tanah",
         "peta ZNT", "PBB zona", "nilai pasar tanah", "owner:dki_dpmptsp", "owner:penilaian_tanah",
         "owner:P2Gresik", "zona nilai", "nilai indikasi rata-rata", "NIR PBB"]
KEY = re.compile(r"znt|njop|nilai|harga|pbb|pajak|nir", re.I)
# Indonesia bbox filter on item extent
def in_id(ext):
    try:
        (x0, y0), (x1, y1) = ext
        return x1 > 94.5 and x0 < 141.5 and y1 > -11.5 and y0 < 6.5 and (x1 - x0) < 60
    except Exception:
        return False

def get(url, **params):
    time.sleep(1.0)
    params["f"] = "json"
    for i in range(3):
        try:
            r = S.get(url, params=params, timeout=40)
            if r.status_code in (403, 429):
                return {"error": {"code": r.status_code}}
            return r.json()
        except Exception as e:
            err = str(e); time.sleep(3)
    return {"error": {"message": err}}

items = {}
for t in TERMS:
    start = 1
    while start > 0 and start <= 300:
        d = get("https://www.arcgis.com/sharing/rest/search",
                q=f'{t} (type:"Feature Service" OR type:"Map Service") access:public', num=100, start=start)
        for r in d.get("results", []):
            if (KEY.search(r.get("title") or "") or t.startswith("owner:")) and in_id(r.get("extent")):
                items[r["id"]] = r
        start = d.get("nextStart", -1)
    print(t, len(items), flush=True)

done = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
for iid, r in items.items():
    if iid in done: continue
    rec = {k: r.get(k) for k in ("id", "title", "owner", "orgId", "type", "url", "licenseInfo", "accessInformation",
                                 "snippet", "extent", "created", "modified", "numViews", "tags")}
    rec["layers"] = []
    url = r.get("url")
    if url:
        svc = get(url)
        if "error" in svc:
            rec["error"] = svc["error"]
        for lyr in (svc.get("layers") or []):
            lu = f"{url.rstrip('/')}/{lyr['id']}"
            m = get(lu)
            c = get(lu + "/query", where="1=1", returnCountOnly="true")
            rec["layers"].append({"id": lyr["id"], "name": lyr.get("name"), "geometryType": m.get("geometryType"),
                                  "count": c.get("count"), "maxRecordCount": m.get("maxRecordCount"),
                                  "capabilities": m.get("capabilities"), "copyrightText": m.get("copyrightText"),
                                  "fields": [(f["name"], f["type"].replace("esriFieldType", "")) for f in (m.get("fields") or [])],
                                  "error": m.get("error") or c.get("error")})
    done[iid] = rec
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), "utf-8")
    print(rec["title"], rec["owner"], [(l["name"], l["count"]) for l in rec["layers"]], flush=True)
print("items", len(done))
