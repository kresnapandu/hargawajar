r"""Resumable download of public ArcGIS FeatureServer layers holding NJOP / ZNT land values.

Output: data/lake/gt_landvalue/<dataset>/<name>.geojson (+ <name>.layer.json metadata, _parts/ pages)
 - pages are fetched with resultOffset ordered by OID, f=geojson, outSR=4326
 - each page is written to .part then renamed; finished layers are skipped when the merged
   file exists and its feature count equals the server count stored in <name>.done.json
Query-only (never uses edit endpoints). UA hargawajar-research/0.1, >=1 s between requests.
Stops on HTTP 403/429 or ArcGIS error 499 (token required).

Run:  C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\gt_landvalue_arcgis_layers.py [name ...]
"""
import json, sys, time
from pathlib import Path
import requests

ROOT = Path(r"C:\dev\hargawajar\data\lake\gt_landvalue")
DPM = "https://gis-dpmptsp.jakarta.go.id/arcgis/rest/services/Hosted"
# (dataset folder, file name, layer url)
LAYERS = [
    # Official: DPMPTSP DKI Jakarta ArcGIS Enterprise (government-operated server)
    ("jakarta_njop_dpmptsp", "njop_2024_jakarta_points", f"{DPM}/njop_2024_jakarta/FeatureServer/0"),
    ("jakarta_njop_dpmptsp", "njop_2024_polygon_dissolve", f"{DPM}/njop_2024/FeatureServer/0"),
    ("jakarta_njop_dpmptsp", "njop_dki_jakarta_2022_polygon", f"{DPM}/njop_dki_jakarta_2022/FeatureServer/0"),
    # Official: Jakarta Satu (Pemprov DKI) portal, item "Parameter Nilai Bangunan" (2022), layer 7
    ("jakarta_znt_jakartasatu", "zona_nilai_tanah",
     "https://jakartasatu.jakarta.go.id/server/rest/services/Hosted/Parameter_Nilai_Bangunan/FeatureServer/7"),
    # Third-party public ArcGIS Online items (NOT official publications; licence unstated)
    ("agol_thirdparty_znt", "kediri_znt_2017_2018_points",
     "https://services8.arcgis.com/mpSDBlkEzjS62WgX/arcgis/rest/services/Hotspot_kenaikan_ZNT_2018_2019/FeatureServer/0"),
    ("agol_thirdparty_znt", "kediri_znt_2018_2019_points",
     "https://services8.arcgis.com/mpSDBlkEzjS62WgX/arcgis/rest/services/Hotspot_kenaikan_ZNT_saa/FeatureServer/0"),
    ("agol_thirdparty_znt", "langkat_znt_2018",
     "https://services5.arcgis.com/PM9R4Df2R9IubE8O/arcgis/rest/services/ZNT_2018_Langkat/FeatureServer/0"),
    ("agol_thirdparty_znt", "kapuas_znt",
     "https://services5.arcgis.com/PM9R4Df2R9IubE8O/arcgis/rest/services/ZNT_Kapuas/FeatureServer/0"),
    ("agol_thirdparty_znt", "znt_2021_dwiranty",
     "https://services5.arcgis.com/PM9R4Df2R9IubE8O/arcgis/rest/services/ZNT_2021/FeatureServer/0"),
]
S = requests.Session(); S.headers["User-Agent"] = "hargawajar-research/0.1"

class Blocked(Exception): pass

def get(url, **p):
    time.sleep(1.0)
    last = None
    for i in range(4):
        try:
            r = S.get(url, params=p, timeout=120)
            if r.status_code in (403, 429):
                raise Blocked(f"HTTP {r.status_code} {url}")
            r.raise_for_status()
            d = r.json()
            if isinstance(d, dict) and "error" in d:
                if d["error"].get("code") in (403, 499, 429):
                    raise Blocked(f"{d['error']} {url}")
                raise RuntimeError(str(d["error"]))
            return d
        except Blocked:
            raise
        except Exception as e:
            last = e; time.sleep(5 * (i + 1))
    raise RuntimeError(f"failed {url}: {last}")

def atomic(path, text):
    tmp = path.with_suffix(path.suffix + ".part"); tmp.write_text(text, "utf-8"); tmp.replace(path)

def fetch(ds, name, url):
    d = ROOT / ds; parts = d / "_parts" / name; parts.mkdir(parents=True, exist_ok=True)
    out, donef = d / f"{name}.geojson", d / f"{name}.done.json"
    if out.exists() and donef.exists():
        dn = json.loads(donef.read_text())
        if dn.get("bytes") == out.stat().st_size:
            print(f"skip {name}: {dn['features']} features"); return
    meta = get(url, f="json")
    atomic(d / f"{name}.layer.json", json.dumps(meta, ensure_ascii=False, indent=1))
    total = get(url + "/query", where="1=1", returnCountOnly="true", f="json")["count"]
    oid = next(f["name"] for f in meta["fields"] if f["type"] == "esriFieldTypeOID")
    page = min(meta.get("maxRecordCount") or 1000, 2000)
    off = 0
    while off < total:
        pf = parts / f"{off:08d}.geojson"
        if not pf.exists():
            g = get(url + "/query", where="1=1", outFields="*", orderByFields=oid, resultOffset=off,
                    resultRecordCount=page, outSR=4326, f="geojson")
            if not g.get("features"):
                break
            atomic(pf, json.dumps(g, ensure_ascii=False))
            print(f"{name}: {off + len(g['features'])}/{total}", flush=True)
        off += page
    feats = []
    for pf in sorted(parts.glob("*.geojson")):
        feats.extend(json.loads(pf.read_text("utf-8"))["features"])
    for f in feats:
        f["geometry"] and f["geometry"].pop("crs", None)
    atomic(out, json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False))
    atomic(donef, json.dumps({"features": len(feats), "server_count": total, "bytes": out.stat().st_size,
                              "url": url, "fetched": time.strftime("%Y-%m-%d")}))
    print(f"done {name}: {len(feats)} features (server {total})", flush=True)

if __name__ == "__main__":
    want = set(sys.argv[1:])
    for ds, name, url in LAYERS:
        if want and name not in want: continue
        try:
            fetch(ds, name, url)
        except Blocked as e:
            print(f"BLOCKED {name}: {e}", flush=True)
        except Exception as e:
            print(f"ERROR {name}: {e}", flush=True)
