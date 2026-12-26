# hargawajar

*Harga wajar* is Indonesian for "fair price". This project estimates fair price ranges for property
in Indonesia (houses, land, shophouses and apartments; for sale and for rent) from public listings
and location features. A map web app shows the range, the price drivers and comparable listings.

> Estimates are based on **asking prices, not transaction prices**, and are not a formal appraisal.

## Pipeline

| Step | Command | Result |
|---|---|---|
| 1. URL list | `hargawajar seed` | ~1.58 million listing URLs from Pinhome's official sitemap |
| 2. Crawl | `hargawajar crawl --limit 6000` | listing details in `data/listings.sqlite` (repeatable, resumes) |
| 3. Population | `hargawajar worldpop` | WorldPop 1 km raster (10 MB) |
| 4. POI + roads | download `indonesia-latest.osm.pbf` from Geofabrik to `data/reference/`, then `hargawajar osm` | local index `osm_index.npz` |
| 5. Features | `hargawajar features` | `data/features.parquet` |
| 6. Model | `hargawajar train` | LightGBM + GNN (P10/P50/P90) and cross-validation metrics in `data/model/` |
| 7. Web | `hargawajar serve` | map at http://127.0.0.1:8000 |

`hargawajar status` shows what is in the database.

**This repository contains code only.** Listings, geodata and trained models are not included, so the
web app works only after you have run the steps above. Most of the location layers come from the
scripts in `scripts/lake/`; features whose data is missing are left empty.

## Setup

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m pip install pytest
```

Developed on Windows with Python 3.13. `lightgbm` and `torch` are pinned because newer versions
crashed or failed to load on that machine.

## Terms used in the code

Stored values keep the Indonesian terms used by the portals:

| Term | Meaning |
|---|---|
| `jual` / `sewa` | for sale / for rent (rents are per year) |
| `rumah`, `tanah`, `ruko`, `apartemen` | house, land, shophouse, apartment |
| `tidak_disebut`, `lainnya` | not stated, other |
| kecamatan, kelurahan | district, urban village |
| ZNT, NJOP | official land value zones, taxable property value |
| UMP, UMK | provincial and city/regency minimum wage |

## Features used by the model

- **Property**: land and building area, bedrooms, floors, electricity, certificate, furnishing.
- **From the description** (keyword rules, `rules.py`): road access, condition, usage, building age,
  frontage, corner lot, gated cluster, private pool, leasehold.
- **POI (OSM)**: distance to schools, universities, hospitals/clinics, markets, banks, malls,
  supermarkets and stations; number of places to eat, shops, schools, banks and offices within 1 and 3 km.
- **Roads and access (OSM)**: nearest road class, distance to main and arterial roads, distance to
  toll gates, road network density, distance to the city centre.
- **Building growth 2016-2023** (Google Open Buildings 2.5D Temporal): building density, growth in
  built-up area, trend, acceleration, growth in count and volume, height index.
- **Settlement history 1985-2015** (WSF-Evolution): share built up by 1985/2000/2015, share built up
  after 2000, median year of development.
- **Population**: WorldPop 2020 density and growth over 2000-2020 and 2010-2020.
- **Socioeconomic**: Meta's Relative Wealth Index (CC BY-NC; disable with `HARGAWAJAR_NO_NC=1`),
  2024 night lights and their growth since 2014.
- **Official land value**: DKI Jakarta ZNT (zone value at the point and the 1.5 km median).
- **2026 minimum wage**: 38 UMP + 253 UMK in `src/hargawajar/reference/umr_2026.csv`.
- **Neighbourhood prices**: median price/m² of the 15 nearest listings of the same type (excluding itself).

## Price data

42,033 listings after cleaning: Pinhome 32,489, DotProperty 2,587, Rumah123 2,475, 99.co 2,464,
Brighton 2,018. `sources.py` harmonises the four extra portals, and an ad that appears on two portals
is counted once. The extra portals cut the median error on non-Pinhome ads from 32.8% to 29.2% and
left Pinhome accuracy unchanged (`scripts/compare_sources.py`; measured with LightGBM before
certificate and furnishing labels were unified in `clean.py`).

Jakarta's ZNT adds 5,786 land reference rows, marked `source_kind=znt` and never scored.

## Model

The result is the 50/50 average of two models. The range is then calibrated with conformal prediction
to cover about 80% of prices in the random test:

- **LightGBM**: quantile regression on log price, separate for sale and rent (ZNT rows weighted 0.3).
- **GNN** (`model/gnn.py`, PyTorch on CPU): graph attention over a graph of nearby listings. Each
  property reads the price/m² of 16 neighbours in its own segment and 8 from other segments, with
  weights learned from distance, difference in area and location features.

Median error in 5-fold cross-validation. "Random" hides individual listings; "new areas" hides whole
cells of about 11 km.

| | LightGBM | GNN | Blend |
|---|---|---|---|
| Sale, random | 26.2% | 25.8% | **25.0%** |
| Rent, random | 24.2% | 24.1% | **23.5%** |
| Sale, new areas | 29.7% | 29.8% | **28.7%** |
| Rent, new areas | 28.0% | 27.8% | **27.0%** |

The blend beats LightGBM by 0.9 points in both tests (95% intervals: 0.8-1.1 and 0.7-1.1). On its own,
the GNN is roughly on par with LightGBM. GNN training is not exactly repeatable: across runs, the
blend's advantage ranged from 0.7 to 0.9 points. Details: `scripts/compare_gnn.py`.

Blend by property type (random test):

| | Sale | Rent |
|---|---|---|
| House | 20.8% | 20.8% |
| Apartment | 22.1% | 17.9% |
| Shophouse | 28.9% | 25.9% |
| Land | 37.3% | 56.8% |

The "price drivers" in the web app come from the LightGBM half only.

`hargawajar train` reuses cross-validation results that are newer than the feature table. After
changing model code, use `hargawajar train --fresh` (about 1.5 hours on CPU).

## Raw data lake (`data/lake/`, not in this repository)

There are nine groups. Resumable download scripts are in `scripts/lake/`, with the collection rules in
`scripts/lake/RULES.md`. The scripts assume the project lives in `C:\dev\hargawajar`; adjust the path
if yours differs.

| Folder | Contents |
|---|---|
| `gt_landvalue` | DKI Jakarta NJOP 2024 and ZNT, NJOP regulation PDFs |
| `gt_transactions` | state auctions, Bank Mandiri foreclosed assets, BI/BIS price indices |
| `google_buildings` | Open Buildings v3 (points + polygons) and 2016-2023 temporal aggregates |
| `settlement_history` | WorldPop 2000-2030, WSF-Evolution, WSF2019, HRSL, GHSL (partial) |
| `overture` | POI, buildings, roads, land use, boundaries |
| `socioeconomic` | RWI, night lights, Ookla, INDO-DAPOER, GDP grid |
| `hazard_terrain` | DEM, floods, land cover, surface water, land subsidence, earthquakes |
| `admin_public` | boundaries down to village level, kelurahan points, minimum wages, facilities, transit, zoning |
| `listings_extra` | Rumah123, 99.co, DotProperty, Brighton and Ray White listings |

## Known limitations

- **Asking prices, not transactions.** Indonesia has no open transaction data. The official
  references available are Jakarta's ZNT/NJOP and auction reserve prices (a lower bound).
- **Land is the weakest segment**: median error of 37% (sale) and 57% (rent).
- **Locations are mostly at kelurahan level.** Listings are placed inside their kelurahan by name
  matching; those without a kelurahan name stay at the district centre.
- **The extra location layers barely improved accuracy** (median sale error 27.3% -> 27.1% in an earlier
  test). The limit is the amount and noise of price data, not location features.
- **Metrics are slightly flattering.** Outliers are removed using the price itself, so the strangest
  ads are not tested.
- **Rent period labels are noisy.** `clean.py` corrects them with an imperfect heuristic.
- **Ad years vary** (2020-2026). `posted_year` is a feature, and predictions use the current year.

## Data licences

Check each source's terms before using this commercially.

- Non-commercial: Meta RWI, Ookla, GEM, GADM.
- No stated licence: the Jakarta ZNT layer, which the province publishes through Jakarta Satu.
- Not collected, because the owners bar AI use: the national Bhumi BPN ZNT and BNPB's InaRISK.

## Crawling rules

Only pages allowed by `robots.txt`, a delay between requests, an honest User-Agent, and a stop when a
site refuses (repeated 403/429). Agent names, phone numbers and emails are not stored, and phone
numbers and emails inside descriptions are masked.

## Explanations by Claude

`explain.py` calls `claude-opus-5-5` through the `anthropic` SDK. Credentials: `ant auth login` or
`ANTHROPIC_API_KEY`. Without credentials the web app still works and uses a template explanation.

## Tests

```
.venv\Scripts\python -m pytest -q
```
