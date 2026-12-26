"""Smaller hazard / coastline layers (one folder per dataset under data/lake/hazard_terrain).

Groups (run all by default, or name them on the command line):
  landslide   NASA Global Landslide Susceptibility Map (GeoTIFF, ~1 km)
  volcano     Smithsonian GVP Volcanoes of the World (Holocene + Pleistocene volcanoes,
              Holocene eruptions) via the official WFS, CSV + GeoJSON
  coast       Natural Earth 10 m coastline / land / minor islands; GSHHG 2.3.7 shapefiles
  seismic     GEM Global Seismic Hazard Map v2023.1 PGA 475-yr raster (Zenodo, CC BY-NC-SA)
  tsunami     Global probabilistic tsunami hazard (Davies et al. 2018) point table (Zenodo)
  subsidence  Davydzenka et al. 2024 global subsidence raster (Zenodo; Indonesia window only,
              pixel-identical clip of ds03.tif) + ds01/ds02 xlsx;
              Java Island InSAR vertical land motion CSV + regional RSL projections (Zenodo)
Zenodo requests are sequential with >= 1.5 s spacing. Resumable.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE, clip_remote, fetch  # noqa: E402

Z = "https://zenodo.org/api/records/{}/files/{}/content"
WFS = ("https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows?service=WFS&version=1.0.0"
       "&request=GetFeature&typeName=GVP-VOTW:{}&outputFormat={}")

GROUPS = {
    "landslide": [
        ("https://gpm.nasa.gov/sites/default/files/downloads/"
         "global-landslide-susceptibility-map-2-27-23.tif",
         "nasa_landslide_susceptibility/global-landslide-susceptibility-map-2-27-23.tif", 1.0),
    ],
    "volcano": [
        (WFS.format(layer, fmt), f"gvp_volcanoes/{layer}.{ext}", 2.0)
        for layer in ("Smithsonian_VOTW_Holocene_Volcanoes",
                      "Smithsonian_VOTW_Pleistocene_Volcanoes",
                      "Smithsonian_VOTW_Holocene_Eruptions")
        for fmt, ext in (("csv", "csv"), ("application/json", "geojson"))
    ],
    "coast": [
        (f"https://naciscdn.org/naturalearth/10m/physical/{n}.zip",
         f"coastline_naturalearth/{n}.zip", 1.0)
        for n in ("ne_10m_coastline", "ne_10m_land", "ne_10m_minor_islands", "ne_10m_reefs",
                  "ne_10m_rivers_lake_centerlines", "ne_10m_lakes")
    ] + [("https://www.soest.hawaii.edu/pwessel/gshhg/gshhg-shp-2.3.7.zip",
          "coastline_gshhg/gshhg-shp-2.3.7.zip", 1.0)],
    "seismic": [
        (Z.format(8409647, "GEM-GSHM_PGA-475y-rock_v2023.zip"),
         "gem_seismic_hazard/GEM-GSHM_PGA-475y-rock_v2023.zip", 1.5),
    ],
    "tsunami": [
        (Z.format(16964551, n), f"tsunami_ptha_2017/{n}", 1.5)
        for n in ("globalPTHA.txt", "README.txt")
    ],
    "subsidence": [
        (Z.format(10223637, "ds01.xlsx"), "subsidence_davydzenka2024/ds01.xlsx", 1.5),
        (Z.format(10223637, "ds02.xlsx"), "subsidence_davydzenka2024/ds02.xlsx", 1.5),
        (Z.format(15786357, "Java_VLM_EW.csv"), "subsidence_java_vlm/Java_VLM_EW.csv", 1.5),
        (Z.format(15786357, "RSL_regional.zip"), "subsidence_java_vlm/RSL_regional.zip", 1.5),
    ],
}


if __name__ == "__main__":
    for g in (sys.argv[1:] or list(GROUPS)):
        for url, rel, gap in GROUPS[g]:
            st, n = fetch(url, LAKE / rel, min_interval=gap, timeout=300, missing_ok=False)
            print(g, rel, st, n, flush=True)
        if g == "subsidence":
            try:
                # ds03.tif is uncompressed, one row per strip: the window read is slow
                # (~10 min, many small range requests) but needs only ~360 MB of 2.77 GB.
                st = clip_remote(Z.format(10223637, "ds03.tif"),
                                 LAKE / "subsidence_davydzenka2024" / "ds03_IDN.tif", strip=120)
            except Exception as e:  # noqa: BLE001
                st = f"error {type(e).__name__}: {str(e)[:300]}"
            print(g, "ds03_IDN.tif", st, flush=True)
