"""(Re)write SOURCE.md for every socioeconomic dataset folder: static notes + live file list with sizes.
Run after downloads finish: python socioeconomic__write_sources.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import LAKE  # noqa: E402

FETCHED = "2026-12-10"
BB = "Indonesia bbox lon 94.5..141.5, lat -11.5..6.5"

NOTES = {
"meta_rwi": """# Meta Relative Wealth Index (RWI) - Indonesia
- URL: https://data.humdata.org/dataset/relative-wealth-index (resource `idn_relative_wealth_index.csv`)
- Script: scripts/lake/socioeconomic_hdx.py meta_rwi
- Licence: **CC BY-NC 4.0 (NON-COMMERCIAL)**. Cite: Chi, Fang, Chatterjee, Blumenstock (2022),
  "Microestimates of wealth for all low- and middle-income countries", PNAS 119(3) e2113658119.
- Coverage: all populated Indonesia; snapshot ~2021 (model trained on DHS surveys + satellite/connectivity features).
- Resolution: Bing tile zoom 14 (~2.4 km) cell centroids; 115,625 rows.
- Columns: `latitude`, `longitude` (cell centroid, WGS84), `rwi` (relative wealth index, within-country
  standardised, roughly -1.4..+2.0; higher = wealthier), `error` (model standard error).
""",
"meta_hrsl_population": """# Meta High Resolution Population Density Maps + Demographic Estimates - Indonesia
- URL: https://data.humdata.org/dataset/indonesia-high-resolution-population-density-maps-demographic-estimates
- Script: scripts/lake/socioeconomic_hdx.py meta_hrsl_population
- Licence: CC BY 4.0. Attribution: "Facebook Connectivity Lab and Center for International Earth Science
  Information Network - CIESIN - Columbia University. 2016. High Resolution Settlement Layer (HRSL).
  Source imagery for HRSL (c) 2016 DigitalGlobe." / Data for Good at Meta.
- Coverage: Indonesia, 2020 estimates. Resolution: 1 arc-second (~30 m) GeoTIFF, value = estimated number
  of people in the pixel for that group (NoData where no settlement detected).
- Files: one zip per group: general (total), men, women, women_of_reproductive_age_15_49,
  children_under_five, youth_15_24, elderly_60_plus; `idn_dg_metadata.json.zip` = imagery metadata.
- IMPORTANT: each zip holds ONE UNCOMPRESSED 87.7 GB GeoTIFF (169200 x 64800 px, float64, NaN nodata,
  extent lon 95..142, lat -11..7). Do not extract. `cog/idn_general_2020_deflate.tif` (353 MB) is a
  deflate/tiled re-encoding of the total-population layer made by scripts/lake/socioeconomic_hrsl_convert.py
  (lossless; window-readable). Run `socioeconomic_hrsl_convert.py men women youth_15_24 ...` for other groups
  (~30-60 min each).
- NOT fetched: the `*_csv.zip` variants (same data as lat/lon/value CSV, ~260 MB each) - script regex
  excludes them; change the regex in DATASETS to add.
""",
"meta_social_connectedness": """# Meta (Facebook) Social Connectedness Index (SCI)
- URL: https://data.humdata.org/dataset/social-connectedness-index
- Script: scripts/lake/socioeconomic_hdx.py meta_social_connectedness
- Licence: CC0 / public domain. Cite Bailey et al. (2018) "Social Connectedness: Measurement, Determinants,
  and Effects", J. Econ. Perspectives.
- Snapshot: late 2025 / Jan 2026 release.
- Files here are the global files FILTERED to rows where user or friend country is Indonesia (`*_IDN.csv`);
  the global originals were deleted to save space. `gadm1` = GADM v? level-1 (province) region codes
  (e.g. IDN.11_1), `geoboundaries_adm1` = geoBoundaries ADM1 ids, `country` = country pairs.
- Columns: `user_country`, `friend_country` (ISO2), `user_region`, `friend_region`, `scaled_sci`
  (relative probability of a Facebook friendship link between the two regions, scaled to max 1e9).
- `all_region_to_country.zip` (kept whole): region -> country SCI incl. `gadm2_to_country.csv`
  (kabupaten-level international connectedness).
- NOT fetched: `gadm2.zip`, `geoboundaries_adm2.zip` (kabupaten-level pairs) - HDX only links to Google
  Drive, which shows a virus-scan interstitial page for large files; download manually:
  https://drive.google.com/uc?export=download&id=1M3XTjZG_bgzGkEZ1tJgZ6qLcuPJU5Ck4 (gadm2) and
  https://drive.google.com/uc?export=download&id=1y6DHFyFpmadbDKYQ0a4UaI7EK-FuJgK8 (geoboundaries adm2).
""",
"meta_commuting_zones": """# Meta Commuting Zones (March 2023)
- URL: https://data.humdata.org/dataset/commuting-zones
- Script: scripts/lake/socioeconomic_hdx.py meta_commuting_zones
- Licence: CC BY 4.0, attribution "Data for Good at Meta".
- File is the global CSV filtered to `country == Indonesia` (155 zones); global file deleted.
- Columns: `region`, `fbcz_id`, `name` (anchor town), `fbcz_id_num`, `cz_gen_ds` (generation date),
  `win_population`, `win_roads_km`, `area` (km2), `country`, `geography` (WKT POLYGON/MULTIPOLYGON, WGS84).
  A commuting zone = area in which people live and work (functional labour/housing market).
""",
"meta_movement_range": """# Meta Movement Range Maps (COVID-era mobility), 2020-03-01 .. 2022-05-22
- URL: https://data.humdata.org/dataset/movement-range-maps
- Script: scripts/lake/socioeconomic_hdx.py meta_movement_range
- Licence: CC BY 4.0, attribution "Data for Good at Meta".
- Original global zips kept; `*_IDN.tsv` = rows with country == IDN extracted (tab-separated).
- Spatial unit: GADM level-2 (kabupaten/kota), daily.
- Columns: `ds` (date), `country`, `polygon_source`, `polygon_id` (GADM id e.g. IDN.1.10_1), `polygon_name`,
  `all_day_bing_tiles_visited_relative_change` (mobility vs Feb-2020 baseline),
  `all_day_ratio_single_tile_users` (share staying put), `baseline_name`, `baseline_type`.
""",
"meta_movement_distribution": """# Meta Movement Distribution Maps (bi-weekly files, Aug-Nov 2026 on HDX at fetch time)
- URL: https://data.humdata.org/dataset/movement-distribution
- Script: scripts/lake/socioeconomic_hdx.py meta_movement_distribution
- Licence: CC BY 4.0, attribution "Data for Good at Meta".
- Global CSVs filtered to `country == IDN` (`*_IDN.csv`); globals deleted. HDX only keeps a rolling window.
- Columns: `gadm_id`, `gadm_name`, `country`, `polygon_level` (GADM level, mostly 2),
  `home_to_ping_distance_category` (`0`, `(0, 10)`, `[10, 100)`, `100+` km from home),
  `distance_category_ping_fraction` (share of location pings in that distance band), `ds` (date).
""",
"meta_cross_gender_ties": """# Meta Cross-Gender Ties (cross-gender friending ratio)
- URL: https://data.humdata.org/dataset/cross-gender-ties
- Script: scripts/lake/socioeconomic_hdx.py meta_cross_gender_ties
- Licence: CC BY 4.0, attribution "Data for Good at Meta". Global files kept whole (small);
  Indonesia rows: region_id starts with `IDN` (34 gadm1, 489 gadm2, 5,499 gadm3 = kecamatan).
- Columns: `region_id`, `region_name`, `country`, `level`, `cgfr_N` = cross-gender friending ratio among a
  user's top-N friends (N = 5..200). See readme.pdf.
""",
"kontur_population": """# Kontur Population - Indonesia, 400 m H3 hexagons
- URL: https://data.humdata.org/dataset/kontur-population-indonesia (files on Kontur public S3)
- Script: scripts/lake/socioeconomic_hdx.py kontur_population
- Licence: CC BY 4.0, attribution "Kontur Population (c) Kontur, https://kontur.io" .
- Three releases: 2022-06-30, 2023-11-01, 2026-12-01 (gzip GeoPackage, EPSG:3857).
- Layer `population`: `h3` (H3 resolution-8 cell id, ~0.74 km2), `population` (people in cell), geometry.
  Built from GHSL, Meta HRSL, Microsoft/OSM buildings.
""",
"cod_ps_idn": """# Indonesia Subnational Population Statistics (COD-PS, UNFPA / BPS)
- URL: https://data.humdata.org/dataset/cod-ps-idn
- Script: scripts/lake/socioeconomic_hdx.py cod_ps_idn
- Licence: see hdx_package.json (`license_title`/`license_other`); HDX COD, humanitarian use, attribute UNFPA/BPS.
- 2020 population by sex and 5-year age group at ADM0/ADM1/ADM2 (kabupaten/kota, P-codes).
- Columns: `year`, `ADM2_EN`, `ADM2_PCODE`, `ADM1_EN`, `ADM1_PCODE`, `T_TL` total, `T_00_04`..`T_75Plus`,
  and `M_*` / `F_*` the same by sex.
""",
"ophi_mpi_idn": """# Indonesia Global Multidimensional Poverty Index (OPHI), province level
- URL: https://data.humdata.org/dataset/idn-mpi
- Script: scripts/lake/socioeconomic_hdx.py ophi_mpi_idn
- Licence: CC0 / public domain. Source: Oxford Poverty & Human Development Initiative; DHS 2017 (+ trends).
- Columns: `Admin 1 Name`, `MPI`, `Headcount Ratio` (%), `Intensity of Deprivation` (%),
  `Vulnerable to Poverty` (%), `In Severe Poverty` (%), `Survey`, dates.
""",
"ookla_speedtest": """# Ookla Speedtest open data - fixed + mobile network performance tiles, Indonesia subset
- URL: https://registry.opendata.aws/speedtest-global-performance/ ; bucket `s3://ookla-open-data`
  (anonymous HTTPS https://ookla-open-data.s3.amazonaws.com/parquet/performance/type=<fixed|mobile>/year=YYYY/quarter=Q/)
- Script: scripts/lake/socioeconomic_ookla.py
- Licence: **CC BY-NC-SA 4.0 (NON-COMMERCIAL, share-alike)**. Attribution: "Speedtest(R) by Ookla(R) Global
  Fixed and Mobile Network Performance Maps. Based on analysis by Ookla of Speedtest Intelligence(R) data
  for [quarter]. Provided by Ookla."
- Coverage: quarterly 2019-Q1 .. latest in bucket; rows whose z16 tile centroid lies in the """ + BB + """.
- Resolution: Web-Mercator zoom-16 tiles (~610 m at the equator).
- Layout: `type=<fixed|mobile>/year=YYYY/quarter=Q/<date>_performance_<type>_tiles_IDN.parquet` (zstd).
- Columns: `quadkey` (z16 Bing quadkey), `avg_d_kbps`, `avg_u_kbps` (mean download / upload speed),
  `avg_lat_ms` (latency), `avg_lat_down_ms`, `avg_lat_up_ms` (loaded latency; only in newer quarters),
  `tests` (number of tests), `devices` (unique devices), `tile_x`, `tile_y` (tile CENTROID lon / lat,
  recomputed from quadkey by the script for every quarter).
- The original WKT `tile` polygon column is NOT stored (it is exactly the z16 tile square of `quadkey`).
- Source quirk: the number of FIXED tiles published for Indonesia (and globally) jumps between ~55-70k and
  ~200k in some quarters (2019Q3-Q4, 2021Q3, 2022Q1 onward) - normalise per quarter before computing growth.
- Tiles with too few tests are absent in the source; presence/absence itself is a signal.
""",
"ntl_harmonized_li_1992_2024": """# Harmonised global night-time lights 1992-2024 (Li, Zhou et al.) - Indonesia clip
- URL: https://doi.org/10.6084/m9.figshare.9828827 (version 10, 2025-08)
- Script: scripts/lake/socioeconomic_ntl.py li
- Licence: CC BY 4.0 (figshare record). Cite: Li, X., Zhou, Y., Zhao, M., Zhao, X. (2020) "A harmonized global
  nighttime light dataset 1992-2018", Scientific Data 7, 168.
- Coverage: annual 1992-2024; clipped to """ + BB + """ (2160 x 5640 px). Global originals deleted.
- Resolution: 30 arc-seconds (~1 km), WGS84.
- Band 1 = DMSP-like digital number 0..63 (saturates in city cores). `*_calDMSP` (1992-2013) = inter-calibrated
  DMSP-OLS; `*_simVIIRS` (2014-2024) = VIIRS converted to DMSP-like DN; `DN_NTL_2013_simVIIRS` = overlap
  year for checking continuity. DN <= 7 is noisy (authors recommend DN > 7 for analysis).
""",
"ntl_viirs_like_chen_1992_2025": """# Global NPP-VIIRS-like night-time lights, Version 2, 1992-2025 (Chen et al.) - Indonesia clip
- URL: https://doi.org/10.7910/DVN/YGIVCD (Harvard Dataverse, dataset version 11)
- Script: scripts/lake/socioeconomic_ntl.py chen   (env NTL_YEARS=a-b restricts years)
- Licence: CC0 1.0. Cite: Chen, Z., Yu, B., Yang, C., et al. (2021) "An extended time series (2000-2018) of
  global NPP-VIIRS-like nighttime light data from a cross-sensor calibration", ESSD 13, 889-906.
- Coverage: annual composites 1992-2025; clipped to """ + BB + """ (4008 x 10464 px). Global zips deleted.
- Resolution: 0.0044916 deg (~16 arc-seconds, ~500 m), WGS84, float32. Grid origin differs by a fraction
  of a pixel between years (resample to a common grid before differencing).
- Band 1 = VIIRS-like radiance (nW cm-2 sr-1); unsaturated in city cores, unlike the DMSP-like series.
  Years <= 2012 are DMSP-derived via cross-sensor model, >= 2013 are composited NPP-VIIRS.
- Only `YYYY_Version2.zip` were taken (the dataset also has Version1 / HasMask variants).
""",
"kummu_gdp_gni_hdi": """# Kummu et al. gridded / subnational GDP per capita, GNI per capita, Gini, HDI
- zenodo_18429133: "Downscaled gridded global dataset for GDP per capita PPP" 1990-2024 update
  (https://zenodo.org/records/18429133), CC BY 4.0. Cite Kummu, Kosonen, Masoumzadeh Sayyar (2025), Scientific Data.
  - `rast_adm2_gdp_perCapita_1990_2024_IDN.tif`: 35 bands (1990..2024), GDP per capita PPP (constant intl $),
    downscaled to admin-2 (kabupaten) and rasterised; `rast_gdpPerCap_..._30arcmin_IDN.tif` coarse version;
    `rast_gdpTot_1990_2024_5arcmin_IDN.tif` (35 annual bands) and `rast_gdpTot_1990_2024_30arcsec_IDN.tif`
    (8 bands: 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2024; fetched with --full): total GDP PPP per cell.
    The adm2 per-capita raster is 5 arc-min; values are constant within a kabupaten.
  - `tabulated_adm{0,1,2}_gdp_perCapita.csv`: GLOBAL tables (filter `iso3 == IDN`; 502 Indonesian adm2 rows);
    columns `GID_2`, `adm2ID`, `iso3`, `NAME_2`, `slope`, `1990`..`2024`.
  - `polyg_adm{1,2}_gdp_perCapita_1990_2024.gpkg`: global polygons with the same attributes.
- zenodo_16410778: "Global subnational Gini coefficient and GNI per capita PPP 1990-2023"
  (https://zenodo.org/records/16410778), CC BY 4.0. Admin-1 (province) level: rasters clipped to Indonesia
  (34 bands = 1990..2023), global tables/gpkg kept whole. `gini_disp` = Gini of disposable income
  (SWIID-based), `gini_WID` = WID-based.
- zenodo_4972425: "Gridded global datasets for GDP and HDI over 1990-2015" (Kummu, Taka, Guillaume 2018,
  Sci. Data), CC0. Global NetCDF kept whole (5 arc-min, annual 1990-2015): `HDI_1990_2015_v2.nc`,
  `GDP_per_capita_PPP_1990_2015_v2.nc`, `admin_areas_GDP_HDI.nc`.
- Script: scripts/lake/socioeconomic_kummu.py [--full]
- Clipped rasters cover the """ + BB + """.
""",
"wb_indodapoer": """# World Bank INDO-DAPOER (Indonesia Database for Policy and Economic Research), source id 45
- URL: https://api.worldbank.org/v2/sources/45/... (open API, no key);
  catalogue: https://datacatalog.worldbank.org/search/dataset/0041056
- Script: scripts/lake/socioeconomic_indodapoer.py
- Licence: CC BY 4.0 (World Bank Open Data terms). Attribution: "World Bank, INDO-DAPOER".
- Coverage: 548 regions (national, 34 provinces, ~510 kabupaten/kota), 274 series, years 1976-2020
  (database last updated 2022-08-11; most kabupaten series populated ~2000-2019/2020).
- `raw/<series>.json.gz`: API response cells for every region x year (incl. nulls).
- `indodapoer_tidy.csv`: non-null observations: `region_id` (e.g. ID.JK = DKI Jakarta, ID.AC.AB = Aceh Barat),
  `region_name` (suffix ", Prop." province / ", Kab." regency / ", Kota" city), `series_id`, `series_name`,
  `year`, `value`.
- `series.csv`: series metadata (id, name, unit, source organisation, note); `regions.csv`: region list + level.
- Themes: GRDP total/sectoral/per capita (current & constant), poverty rate/line/gap, population, household
  per-capita expenditure, HDI, labour, education & health access, infrastructure (electricity, water,
  sanitation, roads), village facilities (PODES), sub-national fiscal revenue/expenditure.
- NOTE region ids are World Bank codes, not BPS codes; join by name or build a crosswalk.
""",
}


def listing(d):
    rows, total = [], 0
    for root, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if not x.startswith("_tmp")]
        for f in sorted(files):
            if f == "SOURCE.md" or f.endswith(".part"):
                continue
            p = os.path.join(root, f)
            sz = os.path.getsize(p)
            total += sz
            rows.append((os.path.relpath(p, d).replace(os.sep, "/"), sz))
    return rows, total


def main():
    for key, text in NOTES.items():
        d = os.path.join(LAKE, key)
        if not os.path.isdir(d):
            print("missing", key)
            continue
        rows, total = listing(d)
        out = text.rstrip() + f"\n- Date fetched: {FETCHED}\n\n## Files ({len(rows)} files, {total / 1e6:.1f} MB)\n"
        if len(rows) > 400:
            out += f"(raw/ listing truncated)\n"
        for r, sz in rows[:400]:
            out += f"- `{r}` - {sz:,} B\n"
        with open(os.path.join(d, "SOURCE.md"), "w", encoding="utf-8") as f:
            f.write(out)
        print(f"{key}: {len(rows)} files, {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
