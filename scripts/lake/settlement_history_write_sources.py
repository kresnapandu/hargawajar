"""(Re)write SOURCE.md for each settlement_history dataset with the on-disk file list."""
from pathlib import Path
import os
import time

LAKE = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history")
TODAY = time.strftime("%Y-%m-%d")


def listing(root, per_dir=True):
    lines, tot, n = [], 0, 0
    for dp, dn, fn in os.walk(root):
        dn.sort()
        fs = [f for f in sorted(fn) if not f.endswith((".part", ".tmp")) and f != "SOURCE.md"]
        if not fs:
            continue
        sz = sum(os.path.getsize(os.path.join(dp, f)) for f in fs)
        tot += sz
        n += len(fs)
        rel = os.path.relpath(dp, root)
        if len(fs) > 25:
            lines.append(f"- `{rel}\\` — {len(fs)} files, {sz / 1e6:.1f} MB (e.g. `{fs[0]}`)")
        else:
            lines.append(f"- `{rel}\\` — {len(fs)} files, {sz / 1e6:.1f} MB")
            if len(fs) <= 25 and not per_dir:
                for f in fs:
                    lines.append(f"  - `{f}` {os.path.getsize(os.path.join(dp, f)) / 1e6:.2f} MB")
    return f"Total on disk at time of writing ({TODAY}): {n} files, {tot / 1e9:.3f} GB\n\n" + "\n".join(lines)


GHSL = r"""# GHSL — Global Human Settlement Layer, release R2023A (EU JRC)

- **Source**: https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/ (open directory), product folders
  `GHS_BUILT_S_GLOBE_R2023A`, `GHS_BUILT_V_GLOBE_R2023A`, `GHS_POP_GLOBE_R2023A`, `GHS_BUILT_H_GLOBE_R2023A`,
  `GHS_SMOD_GLOBE_R2023A` (V2-0), `GHS_BUILT_C_GLOBE_R2023A`. Tile URL pattern:
  `<product>/<layer>/V1-0/tiles/<layer>_V1_0_R<row>_C<col>.zip` (zip = one GeoTIFF + data-package PDF).
- **Release used**: R2023A = newest GLOBE release of these products on the server on the fetch date
  (R2025A exists only for ARCTIC and for the 1 km `GHS_WUP_*` projection products, not downloaded).
- **Licence**: CC BY 4.0, (c) European Union. Attribution: "GHSL Data Package 2023, European Commission, Joint
  Research Centre" + the per-product citation (Pesaresi & Politis 2023 for BUILT-S/V/H/C; Schiavina, Freire,
  Carioli & MacManus 2023 for POP; Schiavina, Melchiorri & Pesaresi 2023 for SMOD). See `GHSL_Data_Package_2023_light.pdf`.
- **Fetched**: 2026-12-10 .. __TODAY__ by `scripts/lake/settlement_history_ghsl.py` (resumable; `_manifest.json` records
  every tile: url, zip member, bytes, CRC32). The script range-downloads only the GeoTIFF member of each tile zip
  (the zips also hold a 1.4 MB PDF copy each); files on disk are the original, unmodified GeoTIFFs.
- **DOWNLOAD IS PARTIAL** - the JRC host delivers 10-100 kB/s from here. Check progress with
  `python scripts/lake/settlement_history_ghsl.py --list`; rerun without arguments to continue.
- **1 km fallback**: `*_4326_30ss` folders hold the same BUILT_S / BUILT_V / POP layers at 30 arc-second
  (~1 km; BUILT_S uint32 m2 per 30ss cell, BUILT_V m3, POP people) for ALL Indonesian tiles - use them where
  the 3ss tile of a region has not arrived yet.
- **Grid used**: WGS84 EPSG:4326, **3 arc-second** (0.000833333 deg; ~92.1 m N-S x ~92.6*cos(lat) m E-W, i.e.
  ~8,480 m2 per cell at Jakarta, NOT 10,000 m2) for BUILT_S, BUILT_V, POP, BUILT_H. No reprojection needed.
  SMOD: WGS84 30 arc-second (~1 km). BUILT_C: Mollweide ESRI:54009 10 m (the only grid it ships in).
- **Tile scheme (WGS84)**: 10 x 10 degree tiles, 12000 x 12000 px (3ss). Column C1 starts at lon -180 (minus a
  ~0.0079 deg grid offset), row R1 at lat ~+89.1. Tile R10_C29 = lon 99.992..109.992, lat -10.900..-0.900.
  Indonesia = rows R9 (lat 9.1..-0.9), R10 (-0.9..-10.9), R11 (-10.9..-20.9; only Rote/Sabu fringe) x
  columns C28..C33 (lon 90..150). R11_C29 does not exist (ocean) -> 17 tiles per layer/epoch.
  Mollweide tiles (BUILT_C) are 1000 x 1000 km: col = floor((x+18041000)/1e6)+1, row = floor((9000000-y)/1e6)+1;
  Java = R10_C29, R10_C30 (+ R11_C29/R11_C30 south of lat ~-8.1 incl. Bali).
- **Temporal coverage**: epochs 1975, 1980, ..., 2020 (observed/interpolated from Landsat + Sentinel-2) and
  2025, 2030 (model PROJECTIONS, not observations). Single epoch 2018 for BUILT_H and BUILT_C.
- **VRT mosaics**: `<layer>.vrt` next to the layer folders mosaics all downloaded tiles of that layer
  (built by `settlement_history_ghsl.py --vrt`; rebuild after more tiles arrive).

## Layers / band meaning (all single-band)

| layer folder | dtype | unit / meaning | nodata |
|---|---|---|---|
| `GHS_BUILT_S_E<yyyy>_..._4326_3ss` | uint16 | m2 of built-up (building footprint/roof) surface in the 3ss cell, 0..~8,600 in Indonesia (hard cap 10000) | none set in 3ss files (PDF: "empty"); sea/outside = 0. (Mollweide 100 m version uses 65535) |
| `GHS_BUILT_S_NRES_E<yyyy>_...` | uint16 | m2 of built-up surface allocated to NON-RESIDENTIAL use (subset of BUILT_S) | as above |
| `GHS_BUILT_V_E<yyyy>_...` | uint32 | m3 of built-up volume in the cell (surface x height) | none set (Mollweide version 4294967295) |
| `GHS_BUILT_V_NRES_E<yyyy>_...` | uint32 | m3 of non-residential built volume | as above |
| `GHS_POP_E<yyyy>_...` | float64 | number of people in the cell (census/CIESIN GPWv4.11 disaggregated on built volume) | -200 |
| `GHS_BUILT_H_ANBH_E2018_...` | float32 | Average Net Building Height, m (height averaged over built surface) | none set |
| `GHS_BUILT_H_AGBH_E2018_...` | float32 | Average Gross Building Height, m (volume / total cell area) | none set |
| `GHS_SMOD_E<yyyy>_..._4326_30ss` | int16 | Degree of urbanisation L2 class: 30 urban centre, 23 dense urban cluster, 22 semi-dense urban cluster, 21 suburban/peri-urban, 13 rural cluster, 12 low-density rural, 11 very-low-density rural, 10 water | -200 |
| `GHS_BUILT_C_MSZ_E2018_..._54009_10` | uint8 | Morphological Settlement Zone, 10 m: 1-3 open space (low/medium/high vegetation), 4 water, 5 road; 11-15 residential built by height class (<=3, 3-6, 6-15, 15-30, >30 m); 21-25 non-residential same height classes | 255 |
| `GHS_BUILT_C_FUN_E2018_..._54009_10` | uint8 | 0 non-built, 1 residential, 2 non-residential | 255 |

Always read `src.nodata` from the file and additionally mask values > 10000 (BUILT_S) / < 0 (POP, SMOD).

## Caveats
- Epochs before ~2000 rely on sparse Landsat MSS/TM; early epochs are smoothed/interpolated, so 5-year deltas
  before 1990 are weak. 2018 Sentinel-2 anchors the series; change is spread backward monotonically
  (built-up never decreases over time in this product).
- 2025/2030 are extrapolations. Use 2020 as "now" for growth features unless you explicitly want the forecast.
- Whole dense cores saturate: old-city cells show ~zero growth by construction.

## Files
__LIST__
"""

WORLDPOP = r"""# WorldPop — Indonesia population rasters

- **Source**: https://data.worldpop.org/GIS/ (open directory of WorldPop, University of Southampton)
  - `Population/Global_2000_2020_1km_UNadj/<year>/IDN/idn_ppp_<year>_1km_Aggregated_UNadj.tif` (2000-2020)
  - `Population/Global_2021_2022_1km_UNadj/{unconstrained,constrained}/<year>/IDN/`
  - `Population/Global_2015_2030/R2025A/<year>/IDN/v1/{1km_ua,100m}/constrained/` (new "Global2" release R2025A)
  - `Population/Global_2000_2020_Constrained/2020/BSGM/IDN/` (2020 100 m constrained)
  - `Population/Global_2000_2020/<year>/IDN/idn_ppp_<year>_UNadj.tif` (100 m unconstrained)
  - `AgeSex_structures/Global_2015_2030/R2025A/<year>/IDN/v1/1km_ua/` (zip of age x sex bands)
- **Licence**: CC BY 4.0. Attribution: "WorldPop (www.worldpop.org), School of Geography and Environmental
  Science, University of Southampton" + dataset DOI (e.g. 10.5258/SOTON/WP00647 for 2000-2020 1 km UNadj,
  10.5258/SOTON/WP00660 for 2020 constrained); R2025A: cite WorldPop Global2 R2025A release note.
- **Fetched**: __TODAY__ by `scripts/lake/settlement_history_worldpop.py` (resumable, original file names).
- **CRS**: EPSG:4326 for all. 1 km = 30 arc-second (0.0083333 deg); 100 m = 3 arc-second (0.00083333 deg).
- **Coverage**: whole Indonesia (lon 94.97..141.02, lat -11.02..6.08).

| folder | what | years | unit | nodata |
|---|---|---|---|---|
| `ppp_1km_UNadj_2000_2020` | unconstrained top-down (random forest) estimate, aggregated to 1 km, adjusted to UN WPP national totals | yearly 2000-2020 | people per 30ss cell (float32) | -99999 |
| `ppp_1km_UNadj_2021_2022` | same method extended; unconstrained + constrained variants | 2021, 2022 | people per cell | -99999 |
| `R2025A_1km_ua_constrained` | Global2 R2025A, constrained to built settlement, UN-adjusted ("UA"), 1 km | yearly 2015-2030 (>= 2024 are projections) | people per cell | read from file |
| `R2025A_100m_constrained` | Global2 R2025A, constrained, 100 m (not UN-adjusted) | yearly 2015-2030 | people per 3ss cell | read from file |
| `ppp_100m_constrained_2020` | 2020 constrained to building footprints (BSGM), raw and UN-adjusted | 2020 | people per 3ss cell | -99999 |
| `ppp_100m_unconstrained_2020`, `ppp_100m_unconstrained_2000_2020` | 100 m unconstrained UN-adjusted | 2020 (+2000/2010/2015) | people per 3ss cell | -99999 |
| `R2025A_agesex_1km_ua` | zip: one tif per sex (f/m/t) x age band (00,01,05,...,90) | 2025, 2015 | people per cell | read from file |

## Caveats
- The 2000-2020 series is ONE model run with covariates per year, anchored on census-based subnational
  projections: year-to-year changes are smooth and partly driven by admin-unit totals (not independent
  observations). Good for decade-scale growth, weak for single-year signal.
- Unconstrained vs constrained and 2000-2020 vs R2025A are different models: never difference across series.
- `data\reference\idn_ppp_2020_1km.tif` (pre-existing) is the 2020 member of a 1 km series; the UNadj 2020
  file here may differ slightly if that one is the non-adjusted version.
- Not obtained: `GIS/Covariates/` (BSGM built-settlement growth layers) -> HTTP 403 on the directory; not probed further.

## Files
__LIST__
"""

WSFEVO = r"""# WSF Evolution 1985-2015 (DLR World Settlement Footprint Evolution v1)

- **Source**: https://download.geoservice.dlr.de/WSF_EVO/files/WSFevolution_v1_<lon>_<lat>/WSFevolution_v1_<lon>_<lat>.tif
- **Licence**: CC BY 4.0. Attribution: "World Settlement Footprint (WSF) Evolution, (c) DLR 2021"; cite Marconcini,
  Metz-Marconcini, Esch & Gorelick (2021), "Understanding Current Trends in Global Urbanisation - The World
  Settlement Footprint Suite", GI_Forum 9(1), 33-38, doi:10.1553/giscience2021_01_s33.
- **Fetched**: __TODAY__ by `scripts/lake/settlement_history_wsf_evolution.py` (resumable).
- **Coverage**: every existing tile intersecting lon 94.5..141.5, lat -11.5..6.5 (161 tiles; all-ocean tiles do not exist).
- **Tiles**: 2 x 2 degree (+ ~0.01 deg overlap), named by lower-left corner (even degrees). 7497 x 7497 px.
- **CRS / resolution**: EPSG:4326, 0.00026949 deg (~30 m, Landsat-derived).
- **Band 1 (int32, no nodata tag)**: YEAR in which the pixel was first classified as settlement:
  1985 (= settled in or before 1985), 1986, ..., 2015; 0 = not settlement by 2015.
  Settlement extent in year Y = pixels with 0 < value <= Y. Yearly, monotonic (no demolition).
- **Caveats**: Landsat gaps (clouds, SLC-off, sparse 1980s/90s archive over Indonesia) cause some change to be
  dated late (visible as jumps, e.g. many pixels dated 2006-2010); sum over >= 5-year windows. Binary settlement
  mask (not a density): saturates in old cores.

## Files
__LIST__
"""

WSF2019 = r"""# WSF 2019 (DLR World Settlement Footprint 2019 v1)

- **Source**: https://download.geoservice.dlr.de/WSF2019/files/WSF2019_v1_<lon>_<lat>.tif (see `WSF2019_README.txt`)
- **Licence**: CC BY 4.0. Cite Marconcini et al. (2021), doi:10.1553/giscience2021_01_s33.
- **Fetched**: __TODAY__ by `scripts/lake/settlement_history_wsf2019.py` (resumable).
- **Coverage**: tiles intersecting lon 94.5..141.5, lat -11.5..6.5. 2 x 2 degree tiles + 0.1 deg buffer, named by lower-left corner.
- **CRS / resolution**: EPSG:4326, ~10 m (Sentinel-1 + Sentinel-2, year 2019).
- **Band 1 (uint8)**: 255 = settlement, 0 = non-settlement.
- **Use**: 2019 end-point for the WSF-Evolution series (different sensor/resolution: aggregate both to a
  common >= 100 m share before differencing; expect a level shift, WSF2019 detects more small rural buildings).

## Files
__LIST__
"""

HRSL = r"""# Meta / CIESIN High Resolution Settlement Layer (HRSL) — Indonesia population 2020

- **Source**: HDX dataset https://data.humdata.org/dataset/indonesia-high-resolution-population-density-maps-demographic-estimates
  (resource URLs resolved with the public CKAN API; `idn_general_2020_geotiff.zip`).
- **Licence**: CC BY 4.0 International. Attribution: "Facebook Connectivity Lab and Center for International Earth
  Science Information Network - CIESIN - Columbia University. 2016. High Resolution Settlement Layer (HRSL).
  Source imagery for HRSL (c) 2016 DigitalGlobe."
- **Fetched**: __TODAY__ by `scripts/lake/settlement_history_hrsl.py` (`--all` adds men/women/children<5/youth 15-24/
  elderly 60+/women 15-49 geotiffs, ~187 MB each; not downloaded).
- **Content**: zip with one GeoTIFF `idn_general_2020.tif`, EPSG:4326, 1 arc-second (0.00027778 deg, ~30 m),
  169200 x 64800 px, lon 95.0..142.0, lat -11.0..7.0; band 1 (float64) = estimated number of people per
  pixel, NaN where no building was detected. WARNING: the tif inside the zip is UNCOMPRESSED (87.7 GB) - do not
  unzip. Use `idn_general_2020_deflate_f32.tif` (float32, DEFLATE, 512 px tiles, nodata NaN) written by
  `settlement_history_hrsl.py --convert`, or read windows through `/vsizip/` (slow). Single epoch (2020 estimates; building detections
  from ~2015-2019 Maxar imagery, census-adjusted) -> a LEVEL feature, not a history.

## Files
__LIST__
"""

for sub, txt in [("ghsl", GHSL), ("worldpop", WORLDPOP), ("wsf_evolution", WSFEVO), ("wsf2019", WSF2019), ("hrsl_meta", HRSL)]:
    root = os.path.join(LAKE, sub)
    if not os.path.isdir(root):
        continue
    out = txt.replace("__TODAY__", TODAY).replace("__LIST__", listing(root, per_dir=(sub in ("ghsl",))))
    with open(os.path.join(root, "SOURCE.md"), "w", encoding="utf-8") as f:
        f.write(out)
    print("wrote", sub)
