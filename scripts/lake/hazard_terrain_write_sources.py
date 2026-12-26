"""(Re)write SOURCE.md for every dataset folder under data/lake/hazard_terrain.

Static description text lives here; the file list with sizes is regenerated from disk, so
re-run this after resuming any download.
"""
import datetime
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from hazard_terrain__common import LAKE  # noqa: E402

FETCHED = "2026-12-10"
BBOX = "Indonesia bbox lon 94.5..141.5, lat -11.5..6.5"

DOCS = {
"copdem_glo30": f"""# Copernicus DEM GLO-30 (30 m global DSM)
- URL: https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_<N|S>dd_00_<E|W>ddd_00_DEM/<same>.tif (AWS Open Data, anonymous)
- Script: scripts/lake/hazard_terrain_copdem.py 30
- Licence: Copernicus DEM licence (free of charge, open; commercial use allowed). Required attribution:
  "(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved."
- Coverage: {BBOX}; every 1x1 degree tile that exists (ocean-only tiles do not exist -> 'missing' in manifest.csv). Acquired 2011-2015 (TanDEM-X).
- Resolution: 1 arc-second (~30 m), 3600x3600 px per tile.
- Raster: 1 band float32, elevation in METRES above EGM2008 geoid; horizontal CRS EPSG:4326 (WGS84); nodata tag = none (sea/voids filled, ocean = 0). Pixel-is-point.
- It is a SURFACE model (includes buildings and canopy), not bare earth.
- Tile name = SW corner, e.g. ..._S07_00_E106_00_DEM covers lat -7..-6, lon 106..107.
""",
"copdem_glo90": f"""# Copernicus DEM GLO-90 (90 m global DSM)
- URL: https://copernicus-dem-90m.s3.amazonaws.com/Copernicus_DSM_COG_30_<N|S>dd_00_<E|W>ddd_00_DEM/<same>.tif
- Script: scripts/lake/hazard_terrain_copdem.py 90
- Licence/attribution: same as GLO-30 ("(c) DLR e.V. 2010-2014 and (c) Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.")
- Coverage: {BBOX}, all existing 1x1 degree tiles. Resolution 3 arc-second (~90 m), 1200x1200 px.
- Raster: float32 elevation in METRES (EGM2008), EPSG:4326, nodata none.
""",
"worldcover_2020": f"""# ESA WorldCover 10 m 2020 (v100)
- URL: https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/map/ESA_WorldCover_10m_2020_v100_<tile>_Map.tif
- Script: scripts/lake/hazard_terrain_worldcover.py 2020
- Licence: CC BY 4.0. Attribution: "(c) ESA WorldCover project 2020 / Contains modified Copernicus Sentinel data (2020) processed by ESA WorldCover consortium". Cite Zanaga et al. 2021, doi:10.5281/zenodo.5571936.
- Coverage: {BBOX}; all existing 3x3 degree tiles (name = SW corner). Year 2020.
- Resolution: 1/12000 degree (~10 m), 36000x36000 px per tile.
- Raster: uint8, EPSG:4326, nodata 0. Classes: 10 Tree cover, 20 Shrubland, 30 Grassland, 40 Cropland, 50 Built-up, 60 Bare/sparse vegetation, 70 Snow and ice, 80 Permanent water bodies, 90 Herbaceous wetland, 95 Mangroves, 100 Moss and lichen.
- NOTE: 2020 (algorithm v100) and 2021 (v200) use different algorithm versions; differences between them are NOT reliable land-cover change.
""",
"worldcover_2021": f"""# ESA WorldCover 10 m 2021 (v200)
- URL: https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_<tile>_Map.tif
- Script: scripts/lake/hazard_terrain_worldcover.py 2021
- Licence: CC BY 4.0. Attribution: "(c) ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium". Cite Zanaga et al. 2022, doi:10.5281/zenodo.7254221.
- Coverage: {BBOX}; all existing 3x3 degree tiles (name = SW corner). Year 2021.
- Resolution ~10 m (1/12000 degree). Raster: uint8, EPSG:4326, nodata 0.
- Classes: 10 Tree cover, 20 Shrubland, 30 Grassland, 40 Cropland, 50 Built-up, 60 Bare/sparse vegetation, 70 Snow and ice, 80 Permanent water bodies, 90 Herbaceous wetland, 95 Mangroves, 100 Moss and lichen.
- NOTE: not directly comparable with the 2020 v100 map (algorithm change).
""",
"cgls_lc100": f"""# Copernicus Global Land Service - Land Cover 100 m, collection 3 (v3.0.1), epochs 2015-2019
- URL: Zenodo records 3939038 (2015), 3518026 (2016), 3518036 (2017), 3518038 (2018), 3939050 (2019);
  https://zenodo.org/api/records/<rec>/files/PROBAV_LC100_global_v3.0.1_<epoch>_<layer>_EPSG-4326.tif/content
- Script: scripts/lake/hazard_terrain_cgls_lc100.py  (add layer names as arguments for more layers; --full for whole global files)
- Licence: CC BY 4.0. Cite Buchhorn et al. 2020, "Copernicus Global Land Service: Land Cover 100m: collection 3" (doi per epoch, e.g. 10.5281/zenodo.3939050). Attribution "Copernicus Service information 2020".
- IMPORTANT: files here are `*_IDN.tif` = pixel-identical WINDOW of the global original (no resampling), read by HTTP range requests; window = {BBOX} snapped outward to the 256-px block grid. The global originals (1.7-7 GB each) were not stored.
- Resolution: 1/1008 degree (~100 m). Raster: uint8, EPSG:4326, nodata 255.
- Layers downloaded: Discrete-Classification-map, BuiltUp-CoverFraction-layer, Tree-CoverFraction-layer (each for 2015..2019). Yearly series -> land-cover CHANGE (same algorithm for all epochs; 2015=base, 2016-2018=conso, 2019=nrt).
- Discrete classes: 0 unknown, 20 Shrubs, 30 Herbaceous vegetation, 40 Cropland, 50 Urban/built-up, 60 Bare/sparse, 70 Snow/ice, 80 Permanent water, 90 Herbaceous wetland, 100 Moss/lichen, 111-116 Closed forest (evergreen needle, evergreen broadleaf, deciduous needle, deciduous broadleaf, mixed, unknown), 121-126 Open forest (same order), 200 Open sea.
- CoverFraction layers: 0..100 = percent of the 100 m pixel covered by that class.
""",
"jrc_gsw": f"""# JRC Global Surface Water v1.4 (1984-2021)
- URL: https://storage.googleapis.com/global-surface-water/downloads2021/<product>/<product>_<lon>E_<lat>{{N|S}}v1_4_2021.tif
- Script: scripts/lake/hazard_terrain_gsw.py
- Licence: free and open under the Copernicus programme; attribution "Source: EC JRC/Google". Cite Pekel et al. 2016, Nature 540, 418-422, doi:10.1038/nature20584.
- Coverage: 18 tiles of 10x10 degree (lon 90..150E, lat 10N..20S; tile named by NW corner) x 6 products. Landsat 1984-2021.
- Resolution: 0.00025 degree (~30 m), 40000x40000 px. uint8, EPSG:4326. The GeoTIFFs carry NO nodata tag - use the codes below.
- occurrence: 0..100 = % of valid observations with water (0 = never water); 255 = no data.
- change (occurrence change intensity 1984-1999 vs 2000-2021): 0..200 where 100 = no change, 0 = -100 % (loss), 200 = +100 % (gain); 253 = not water, 254 = unable to calculate, 255 = no data.
- seasonality: 0..12 = months with water in 2021 (12 = permanent); 255 = no data.
- recurrence: 0..100 = % of years water returned; 255 = no data.
- transitions (first vs last year): 0 not water, 1 Permanent, 2 New permanent, 3 Lost permanent, 4 Seasonal, 5 New seasonal, 6 Lost seasonal, 7 Seasonal to permanent, 8 Permanent to seasonal, 9 Ephemeral permanent, 10 Ephemeral seasonal; 255 no data.
- extent (maximum water extent): 0 not water, 1 water ever detected; 255 no data.
""",
"jrc_glofas_flood": f"""# JRC / CEMS-GloFAS Global River Flood Hazard Maps v2.1.2
- URL: https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/CEMS-GLOFAS/flood_hazard/  (RP<n>/, Permanent_WaterBodies/, Spurious_Depths/)
- Script: scripts/lake/hazard_terrain_jrc_flood.py
- Licence: CC BY 4.0 per copyright.txt ((c) European Union); README.txt names "Open Data Commons Open Database License v1.0". Credit: Baugh et al. (2024), "Global river flood hazard maps", European Commission JRC / Copernicus Emergency Management Service. README.txt, CHANGELOG.txt, copyright.txt stored alongside.
- Coverage: the 14 10x10 degree tiles intersecting {BBOX} (IDs 202,203,211,212,220,221,222,232,233,234,242,243,251,252; tile_extents.geojson). RIVERINE (fluvial) flooding only, rivers with upstream area > ~500 km2; no pluvial/urban-drainage or coastal flooding; no flood defences.
- Resolution: 3 arc-second (~90 m), 11999x11999 px per tile.
- `RP<n>/ID<id>_<tile>_RP<n>_depth.tif`: float32 water depth in METRES for return periods 10, 20, 50, 75, 100, 200, 500 years; EPSG:4326; nodata -9999 (= not flooded / outside model).
- `..._depth_reclass.tif`: uint8 classes 1: <1 m, 2: 1-<3 m, 3: 3-<10 m, 4: >10 m; nodata 255.
- `Permanent_WaterBodies/*_permanent_water.tif`: mask of permanent water used to patch maps.
- `Spurious_Depths/*_spurious_depth_areas.tif`: mask where depths > 10 m in small channels are unreliable (treat depth with caution).
""",
"aqueduct_floods": f"""# WRI Aqueduct Floods Hazard Maps v2 (riverine + coastal)
- URL: https://aqueduct.wridata.org/AqueductFloods20/index.html (+ <filename>); index.html and _Aqueduct_Floods_Data_Dictionary.xlsx stored here.
- Script: scripts/lake/hazard_terrain_aqueduct_floods.py
- Licence: CC BY 4.0 (WRI). Cite Ward et al. 2020, "Aqueduct Floods Methodology", WRI Technical Note.
- Coverage: GLOBAL files (kept whole). Resolution 30 arc-second (~1 km), 43200x21600 px.
- Raster: float32 inundation depth in METRES, EPSG:4326, nodata -9999; 0 = not flooded.
- Subset downloaded: return periods 10 and 100 years.
  - inunriver_historical_000000000WATCH_1980_rp<RP>.tif  : riverine, baseline climate (1960-1999)
  - inunriver_rcp8p5_<GCM>_<2050|2080>_rp<RP>.tif        : riverine, RCP8.5, 5 GCMs (NorESM1-M, GFDL-ESM2M, HadGEM2-ES, IPSL-CM5A-LR, MIROC-ESM-CHEM)
  - inuncoast_historical_<wtsub|nosub>_hist_rp<RP>_0.tif : coastal, baseline, with/without land subsidence
  - inuncoast_rcp8p5_<wtsub|nosub>_<2050|2080>_rp<RP>_0.tif : coastal, RCP8.5, median sea-level rise
- Not downloaded (script can): other return periods (2,5,25,50,250,500,1000), RCP4.5, year 2030, 5th/50th percentile SLR variants. No flood protection assumed in the hazard maps.
""",
"deltares_coastal_floods": f"""# Deltares Global Flood Maps v2021.06 (coastal flooding with sea-level rise)
- URL: https://deltaresfloodssa.blob.core.windows.net/floods/v2021.06/global/MERITDEM/90m/GFM_global_MERITDEM90m_<2018|2050>slr_rp<RP>_masked.nc
  Needs an anonymous read-only SAS token from https://planetarycomputer.microsoft.com/api/sas/v1/token/deltares-floods (no account).
  Catalogue: https://planetarycomputer.microsoft.com/dataset/deltares-floods
- Script: scripts/lake/hazard_terrain_deltares_floods.py
- Licence: CDLA-Permissive-1.0 (Community Data License Agreement - Permissive). Credit Deltares; Planetary Computer.
- Coverage: GLOBAL NetCDF4 files (kept whole, ~1.1 GB each). Sea level of 2018 and projected 2050; return periods 10 and 100 years downloaded (0,2,5,25,50,250 available).
- Resolution: 3 arc-second (~90 m), MERIT-DEM based bathtub-with-attenuation model (GTSMip6 water levels).
- Variable `inun` (float32, 432000x216000, dims time=1,lat,lon): coastal inundation depth in METRES above terrain; 0 = dry land, _FillValue/nodata -9999 (sea / outside model). NO CRS is embedded in the file - coordinates are WGS84 lat/lon (treat as EPSG:4326). Open with rasterio as NETCDF:"<file>":inun (windowed reads are fast) or xarray.
- Coastal flooding only; no defences.
""",
"nasa_landslide_susceptibility": """# NASA Global Landslide Susceptibility Map
- URL: https://gpm.nasa.gov/sites/default/files/downloads/global-landslide-susceptibility-map-2-27-23.tif
- Script: scripts/lake/hazard_terrain_misc_hazards.py landslide
- Licence: NASA open data (no restriction; acknowledge NASA GSFC). Cite Stanley & Kirschbaum 2017, Natural Hazards 87, 145-164.
- Coverage: global land 60S..72N; static. Resolution 30 arc-second (~1 km).
- Raster: int8, EPSG:4326, nodata 127. Values = susceptibility class 1 (very low) .. 5 (very high); 0 = water/none.
""",
"gvp_volcanoes": """# Smithsonian Global Volcanism Program - Volcanoes of the World
- URL: official WFS https://webservices.volcano.si.edu/geoserver/GVP-VOTW/ows (typeNames GVP-VOTW:Smithsonian_VOTW_Holocene_Volcanoes, ..._Pleistocene_Volcanoes, ..._Holocene_Eruptions; outputFormat csv / application/json)
- Script: scripts/lake/hazard_terrain_misc_hazards.py volcano
- Licence/terms: Smithsonian Institution GVP; citation required: Global Volcanism Program, Volcanoes of the World (v. 5.x), Smithsonian Institution, https://doi.org/10.5479/si.GVP.VOTW5-2024.5.2 . Check https://volcano.si.edu terms before redistribution.
- Coverage: global point lists (filter Country == Indonesia). CRS EPSG:4326.
- Volcano columns: Volcano_Number, Volcano_Name, Volcanic_Landform, Primary_Volcano_Type, Last_Eruption_Year (negative = BCE), Country, Region, Subregion, Geological_Summary, Latitude, Longitude, Elevation (m), Tectonic_Setting, Geologic_Epoch, Evidence_Category, Major_Rock_Type, photo fields.
- Eruption columns: Volcano_Number, Eruption_Number, Activity type, ExplosivityIndexMax (VEI), StartDate/EndDate parts, evidence.
""",
"coastline_naturalearth": """# Natural Earth 1:10m physical vectors
- URL: https://naciscdn.org/naturalearth/10m/physical/<name>.zip  (ne_10m_coastline, ne_10m_land, ne_10m_minor_islands, ne_10m_reefs, ne_10m_rivers_lake_centerlines, ne_10m_lakes)
- Script: scripts/lake/hazard_terrain_misc_hazards.py coast
- Licence: public domain (no attribution required; "Made with Natural Earth" appreciated).
- Coverage: global; zipped ESRI shapefiles, EPSG:4326. Scale 1:10,000,000 (coastline generalised to ~hundreds of metres - use GSHHG full resolution or OSM for precise distance-to-coast).
""",
"coastline_gshhg": """# GSHHG 2.3.7 - Global Self-consistent, Hierarchical, High-resolution Geography (shapefiles)
- URL: https://www.soest.hawaii.edu/pwessel/gshhg/gshhg-shp-2.3.7.zip
- Script: scripts/lake/hazard_terrain_misc_hazards.py coast
- Licence: GNU LGPL. Cite Wessel & Smith 1996, JGR 101, 8741-8743.
- Coverage: global. Zip holds GSHHS_shp/<f|h|i|l|c>/GSHHS_<res>_L<1..6>.shp (f = full resolution; L1 = land/ocean shoreline, L2 lakes, ...) and WDBII rivers/borders. EPSG:4326.
- Use GSHHS_f_L1 for distance-to-coast.
""",
"gem_seismic_hazard": """# GEM Global Seismic Hazard Map v2023.1 - PGA, 475-year return period, rock
- URL: https://zenodo.org/records/8409647 (GEM-GSHM_PGA-475y-rock_v2023.zip)
- Script: scripts/lake/hazard_terrain_misc_hazards.py seismic
- Licence: **CC BY-NC-SA 4.0 - NON-COMMERCIAL, share-alike.** Commercial use needs a licence from GEM Foundation. Cite Johnson et al. 2023, GEM Global Seismic Hazard Map (version 2023.1), doi:10.5281/zenodo.8409647.
- Coverage: global land. Raster interpolated from ~6 km hazard points.
- Files: the original zip plus `extracted/` (v2023_1_pga_475_rock_3min.tif, LICENSE.txt, README.txt).
- Raster: 7200x3000 px, 0.05 degree (3 arc-min, ~5.5 km), float64, EPSG:4326, nodata 1.7976931348623157e+308.
- Value: peak ground acceleration in g (fraction of gravity) with 10 % probability of exceedance in 50 years (475-yr RP) on reference rock (Vs30 760-800 m/s).
""",
"tsunami_ptha_2017": """# Global probabilistic tsunami hazard assessment (Davies et al. 2018) - point table
- URL: https://zenodo.org/records/16964551 (globalPTHA.txt, README.txt)
- Script: scripts/lake/hazard_terrain_misc_hazards.py tsunami
- Licence: CC BY (Geoscience Australia & NGI 2017). Cite Davies et al. 2018, "A global probabilistic tsunami hazard assessment from earthquake sources", Geol. Soc. London SP456, doi:10.1144/SP456.5.
- Content: globalPTHA.txt = ';'-separated table, 17,975 coastal hazard points worldwide. NOT a raster. Authors warn global results are not for local-scale use.
- Columns: FID; rate_5..rate_2000 = mean exceedance rate (events/year) of run-up height 5..2000 CENTIMETRES; ari10, ari50, ari100, ari200, ari500, ari1000, ari2500 = run-up height in METRES for mean return period 10..2500 years (clipped to [0.1, 20]; 0.1 means <= 0.1, 20 means >= 20); ari500P / ari500M = upper / lower 95 % credible limit of the 500-yr run-up; ari500LL, ari500ZL = sensitivity variants; POINT_X = longitude (degrees, may be on a 0..360 scale - wrap to -180..180), POINT_Y = latitude. CRS WGS84.
- No open global tsunami RASTER was collected: the GFDRR GeoNode GTM layers (geonode-gfdrrlab.org) carry an `ai-train=no` content signal in robots.txt and were not fetched.
""",
"subsidence_davydzenka2024": f"""# Global land subsidence prediction (Davydzenka, Tahmasebi & Shokri 2024)
- URL: https://zenodo.org/records/10223637 (ds01.xlsx, ds02.xlsx, ds03.tif)
- Script: scripts/lake/hazard_terrain_misc_hazards.py subsidence
- Licence: CC BY 4.0. Cite Davydzenka, Tahmasebi & Shokri 2024, "Unveiling the Global Extent of Land Subsidence: The Sinking Crisis", Geophys. Res. Lett., doi:10.1029/2023GL104497.
- ds03_IDN.tif = pixel-identical window ({BBOX}) of the global raster ds03.tif (2.77 GB, not stored whole). 30 arc-second (0.008333 deg, ~1 km), float32, EPSG:4326, nodata -9999. Value = ML-predicted subsidence rate, positive = sinking (paper reports mm/year; Indonesia window: 1st/50th/99th percentile 1.5 / 3.9 / 31.7, range -8.3..50.8; verify unit against ds01 before use).
- CAVEAT (checked 2026-12-10): the raster is NODATA over dense urban cores - e.g. Kelapa Gading / North Jakarta, most of Semarang, Surabaya and central Medan have no value. It is therefore of limited use exactly where urban subsidence matters; use subsidence_java_vlm (InSAR) for Java cities.
- ds01.xlsx: global compilation of observed subsidence rates (training points). ds02.xlsx: zonal statistics and feature importance.
- This replaces Hasan et al. 2023 (HydroShare db187b7e328c4158879926d8f9a6dccd, CC BY 4.0, Prediction_results.zip 201 MB): HydroShare robots.txt disallows /hsapi and /django_irods/download/, so it was not fetched automatically - download manually in a browser if wanted.
""",
"subsidence_java_vlm": """# Java Island vertical land motion (InSAR) and regional relative sea-level projections
- URL: https://zenodo.org/records/15786357 (Java_VLM_EW.csv, RSL_regional.zip)
- Script: scripts/lake/hazard_terrain_misc_hazards.py subsidence
- Licence: CC BY 4.0. Cite the Zenodo record: Datasets for "Land Subsidence on Java Island and its Contributions to Relative Sea Level Change" (2025), doi:10.5281/zenodo.15786357.
- Java_VLM_EW.csv: 4,042,229 InSAR points (header + rows), WGS84. Columns: Longitude, Latitude (deg), VLM_cm_per_yr (vertical land motion, cm/year, negative = subsidence, IGS14 frame), VLM_sd_cm_per_yr, EW_cm_per_yr (east-west motion, local frame), EW_sd_cm_per_yr.
- RSL_regional.zip: probabilistic relative sea-level change projections (FACTS) on a 1 km grid along northern Java for SSP1-1.9 .. SSP5-8.5, medium- and low-confidence.
- Coverage: Java only (covers North Jakarta, Semarang, Pekalongan subsidence hotspots).
""",
"bnpb_inarisk": """# BNPB InaRISK hazard index rasters - NOT DOWNLOADED (script only)
- Service: https://gis.bnpb.go.id/server/rest/services/inarisk/<LAYER>/ImageServer (anonymous ArcGIS ImageServer; capabilities Image,Metadata,Mensuration; 100 m; EPSG:3395; float32 index 0..1). Layers include INDEKS_BAHAYA_BANJIR, _BANJIRBANDANG, _TANAHLONGSOR, _GEMPABUMI, _TSUNAMI, _CUACAEKSTRIM, _LIKUEFAKSI, _GUNUNGAPI, _GEA, _KEKERINGAN, _KARHUTLA, INDEKS_MULTI_BAHAYA.
- Script: scripts/lake/hazard_terrain_inarisk.py --i-have-checked-terms
- Why not run: https://gis.bnpb.go.id/robots.txt sets `Content-Signal: search=yes,ai-train=no,use=reference` as a condition of access and disallows AI agents (ClaudeBot, anthropic-ai, Claude-Web, GPTBot ...). Using the layers as model-training features may conflict with that. Needs a human decision or permission from BNPB (https://inarisk.bnpb.go.id).
""",
}


def human(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.1f} {u}" if u != "B" else f"{n} B"
        n /= 1024


if __name__ == "__main__":
    for folder, text in DOCS.items():
        d = LAKE / folder
        if not d.exists():
            if folder != "bnpb_inarisk":
                print("skip (no folder):", folder)
                continue
            d.mkdir(parents=True)
        files = sorted(p for p in d.rglob("*") if p.is_file() and p.name != "SOURCE.md"
                       and not p.name.endswith(".part"))
        parts = sorted(p for p in d.rglob("*.part"))
        total = sum(p.stat().st_size for p in files)
        lines = [text.rstrip(), "", f"- Date fetched: {FETCHED} (file list generated "
                 f"{datetime.date.today().isoformat()})",
                 f"- Files on disk: {len(files)} files, {human(total)}"
                 + (f"; {len(parts)} incomplete .part file(s) - re-run the script" if parts
                    else ""), "", "## File list", "", "| file | bytes |", "|---|---|"]
        lines += [f"| {p.relative_to(d).as_posix()} | {p.stat().st_size} |" for p in files]
        (d / "SOURCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{folder}: {len(files)} files {human(total)} parts={len(parts)}")
