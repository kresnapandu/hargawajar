"""BNPB InaRISK hazard-index rasters (flood, landslide, ...) via ArcGIS ImageServer exportImage.

STATUS: NOT RUN by the data-lake agent (2026-12-10). Reason:
  The services live on https://gis.bnpb.go.id/server/rest/services/inarisk/<NAME>/ImageServer
  (anonymous, capabilities "Image,Metadata,Mensuration", native 100 m, EPSG:3395, F32 0..1).
  They are technically open, but https://gis.bnpb.go.id/robots.txt states, as a condition of
  access, `Content-Signal: search=yes,ai-train=no,use=reference` and disallows AI agents
  (ClaudeBot, anthropic-ai, Claude-Web, GPTBot, ...). Using the rasters as training
  features for a price model may conflict with "ai-train=no". A human should decide /
  ask BNPB (InaRISK is a public-service portal: https://inarisk.bnpb.go.id) before running.
  To run you must pass --i-have-checked-terms.

What it does: exports each layer over its full extent at 100 m in 4000x4000 px GeoTIFF tiles
(~65 tiles per layer), 1 request every 2 s, resumable (.part then rename).

Usage:
  python hazard_terrain_inarisk.py --i-have-checked-terms [LAYER ...]
Default layers: INDEKS_BAHAYA_BANJIR INDEKS_BAHAYA_TANAHLONGSOR
Others: INDEKS_BAHAYA_BANJIRBANDANG INDEKS_BAHAYA_GEMPABUMI INDEKS_BAHAYA_TSUNAMI
        INDEKS_BAHAYA_CUACAEKSTRIM INDEKS_BAHAYA_LIKUEFAKSI INDEKS_BAHAYA_GUNUNGAPI
        INDEKS_BAHAYA_GEA INDEKS_BAHAYA_KEKERINGAN INDEKS_BAHAYA_KARHUTLA INDEKS_MULTI_BAHAYA
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, fetch, session  # noqa: E402

ROOT = "https://gis.bnpb.go.id/server/rest/services/inarisk"
DEFAULT = ["INDEKS_BAHAYA_BANJIR", "INDEKS_BAHAYA_TANAHLONGSOR"]
TILE = 4000   # px (server max 15000 x 4100)
RES = 100.0   # metres (EPSG:3395)

if __name__ == "__main__":
    args = sys.argv[1:]
    if "--i-have-checked-terms" not in args:
        sys.exit(__doc__)
    layers = [a for a in args if not a.startswith("--")] or DEFAULT
    for layer in layers:
        out = LAKE / "bnpb_inarisk" / layer
        meta = session().get(f"{ROOT}/{layer}/ImageServer", params={"f": "json"},
                             timeout=60).json()
        out.mkdir(parents=True, exist_ok=True)
        (out / "service.json").write_text(__import__("json").dumps(meta, indent=1),
                                          encoding="utf-8")
        e = meta["extent"]
        wkid = e["spatialReference"]["wkid"]
        y = e["ymax"]
        row = 0
        while y > e["ymin"]:
            x = e["xmin"]
            col = 0
            while x < e["xmax"]:
                bbox = f"{x},{y - TILE * RES},{x + TILE * RES},{y}"
                url = (f"{ROOT}/{layer}/ImageServer/exportImage?bbox={bbox}&bboxSR={wkid}"
                       f"&imageSR={wkid}&size={TILE},{TILE}&format=tiff&pixelType=F32"
                       f"&interpolation=RSP_NearestNeighbor&noData=-9999&f=image")
                dest = out / f"{layer}_r{row:02d}_c{col:02d}.tif"
                if not dest.exists():
                    st, n = fetch(url, dest, min_interval=2.0, timeout=300, missing_ok=False)
                    print(layer, dest.name, st, n, flush=True)
                    if st.startswith("blocked"):
                        sys.exit("Server refused (403/429): stop, do not retry.")
                    time.sleep(0.1)
                x += TILE * RES
                col += 1
            y -= TILE * RES
            row += 1
