# hargawajar: fair property prices in Indonesia

*Harga wajar* means "fair price" in Indonesian. Pick a point on the map, enter the size of the
property, and the app gives a low, middle and high price for a **house, apartment, shophouse or plot
of land, for sale or for rent**, anywhere in Indonesia. It also shows what pushed the price up or down
and which nearby listings it was compared with.

![The web app with an estimate for a house in Bintaro](docs/app.jpg)

<sub>Map © OpenStreetMap contributors</sub>

> **Read this first.** The model learns from *asking* prices in public ads, not from completed sales,
> because Indonesia has no open sales data. Treat the result as a reference point, not a formal
> appraisal or investment advice.

**At a glance**

| | |
|---|---|
| Training data | 42,033 cleaned listings from five portals |
| Typical error (median) | 25.0% for sale, 23.5% for rent |
| Best and worst segment | apartments for rent 17.9%, land for rent 56.8% |
| Price range | contains the asking price about 80% of the time |
| Method | average of LightGBM and a graph neural network |

Contents: [Method](#method) · [Accuracy](#accuracy) · [Data](#data) · [Limitations](#limitations) ·
[Run it yourself](#run-it-yourself) · [Licences and crawling rules](#data-licences)

## Method

![Animated diagram: five data sources are cleaned into features, go through two models, and are averaged into a price range](docs/pipeline.svg)

### 1. Collect and clean

Ads from the portals use different words for the same thing, so certificates, furnishing and place
names are first mapped to one vocabulary. Then `clean.py` removes duplicates and implausible prices,
and corrects rents that are labelled monthly but are clearly yearly. An ad that appears on two portals
is counted once. All rents are stored per year.

### 2. Describe each property with 80 features

| Group | Examples | Source |
|---|---|---|
| Property | land and building area, bedrooms, floors, electricity, certificate, furnishing | listing |
| From the ad text | road access, condition, corner lot, gated cluster, pool, frontage, building age | keyword rules in `rules.py` |
| Nearby places | distance to schools, hospitals, malls, stations; number of shops and offices within 1 and 3 km | OpenStreetMap |
| Access | nearest road class, distance to main roads, toll gates and the city centre | OpenStreetMap |
| Growth | built-up area 1985-2015, building growth 2016-2023 | satellite: WSF-Evolution, Google Open Buildings |
| People and income | population density and growth, relative wealth, night lights, 2026 minimum wage | WorldPop, Meta, government figures |
| Official land value | zone value at the point and around it | Jakarta only (ZNT, the official land value zones) |
| Neighbourhood price | median price per m² of the 15 nearest listings of the same type, never including itself | listings |

### 3. Two models that work differently

**LightGBM** builds thousands of small decision trees on the feature table. It is good at rules such
as "larger plots cost less per m²". There are separate models for sale and rent, each predicting a low
(10th percentile), middle and high (90th percentile) price.

**The graph neural network** treats listings as points connected to their neighbours. To price a
property, it looks at the 16 nearest listings of the same kind and 8 of other kinds, learns how much
attention each one deserves, and combines their prices per m².

![Animated diagram: nearby listings send information to the property being priced, with stronger lines for more relevant neighbours](docs/graph-network.svg)

### 4. Average and calibrate

The final estimate is a 50/50 average of the two, calculated on the log price. The low-to-high range is
then widened slightly, using held-out listings, until it contains about 80% of real asking prices
(conformal calibration).

The "price drivers" shown in the app come from the LightGBM half only.

## Accuracy

### How it was tested

Every number below comes from listings the model had not seen, using five rounds of cross-validation.
There are two versions of the test, because a random split alone looks better than real life:

![Animated maps of Jakarta: the random test hides scattered listings, the new-area test hides whole squares](docs/cross-validation.svg)

- **Random test**: hides one listing in five. This is the situation in a city with plenty of data.
- **New-area test**: hides whole squares of about 11 km. This is the situation in a place where no
  listings were collected.

### Results

*Median error* means that half of the estimates are closer to the asking price than this, and half
are further away.

![Bar chart of median error for LightGBM, the graph network and their average](docs/accuracy-models.svg)

The two models are about equally good alone, but they make different mistakes, so the average beats
LightGBM by about 0.9 percentage points in both tests (95% intervals: 0.8 to 1.1 and 0.7 to 1.1).
Graph network training is not exactly repeatable; between runs the gain varied from 0.7 to 0.9 points.

![Bar chart of median error by property type](docs/accuracy-by-type.svg)

![Line chart: share of estimates within a given distance of the asking price](docs/error-distribution.svg)

![Density charts of estimate against asking price for sale and rent](docs/estimate-vs-asking.svg)

The estimates follow asking prices across a very wide span, from tens of millions to more than a
hundred billion rupiah. At the extremes they lean towards the middle: the cheapest 5%
of ads are typically estimated 54% (sale) or 63% (rent) too high, and the most expensive 5% are estimated
35% or 40% too low.

![Bar chart: share of asking prices inside the predicted range, by property type](docs/range-coverage.svg)

<details>
<summary>All numbers in a table (final averaged model)</summary>

| | Listings | Median error, random | Within ±20%, random | Median error, new areas | Within ±20%, new areas |
|---|---:|---:|---:|---:|---:|
| **For sale, all** | 25,719 | 25.0% | 41% | 28.7% | 36% |
| House | 10,875 | 20.8% | 48% | 23.6% | 43% |
| Apartment | 4,419 | 22.1% | 46% | 28.4% | 37% |
| Shophouse | 4,842 | 28.9% | 36% | 31.3% | 34% |
| Land | 5,583 | 37.3% | 29% | 42.8% | 25% |
| **For rent, all** | 16,314 | 23.5% | 44% | 27.0% | 38% |
| House | 5,669 | 20.8% | 48% | 23.2% | 43% |
| Apartment | 3,952 | 17.9% | 54% | 24.7% | 41% |
| Shophouse | 5,036 | 25.9% | 40% | 28.6% | 36% |
| Land | 1,657 | 56.8% | 17% | 58.8% | 16% |

</details>

## Data

![Dot map of Indonesia: listings are concentrated in Java and Bali](docs/coverage-map.svg)

Listings are concentrated in Java and Bali. Elsewhere the model relies on location features and distant
comparisons, and the app marks such estimates with lower confidence.

| Portal | Listings after cleaning |
|---|---:|
| Pinhome | 32,489 |
| DotProperty | 2,587 |
| Rumah123 | 2,475 |
| 99.co | 2,464 |
| Brighton | 2,018 |

Another 5,786 official land values from Jakarta help train the land model with a low weight. They are
never used to measure accuracy.

**This repository contains code only.** Listings, geodata and trained models are not included.

## Limitations

- **Asking prices are not sale prices.** Sellers often ask for more than they get, and the model cannot
  see that difference.
- **Land is hard.** The median error is 37% for sale and 57% for rent. Zoning, road frontage and land
  status matter a lot, but ads rarely state them.
- **Locations are approximate.** Most ads only name a village or district, so two streets in the same
  village can get the same location.
- **The extra map layers help only a little.** In an earlier test they cut the median sale error from
  27.3% to 27.1%. More and cleaner price data matters more: adding four portals cut the error on
  non-Pinhome ads from 32.8% to 29.2%.
- **The metrics are slightly flattering.** Implausible prices are removed before testing, so the
  strangest ads are not counted.
- **Ads date from 2020 to 2026.** The ad year is a feature, and estimates use the current year.

## Run it yourself

Developed on Windows with Python 3.13. `lightgbm` and `torch` are pinned because newer versions crashed
or failed to load on that machine.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q
```

The web app needs a trained model, so run these steps in order:

| Step | Command | Result |
|---|---|---|
| 1. List ads | `hargawajar seed` | about 1.58 million listing URLs from Pinhome's official sitemap |
| 2. Collect | `hargawajar crawl --limit 6000` | listing details in `data/listings.sqlite`; run again to continue |
| 3. Population | `hargawajar worldpop` | WorldPop 1 km grid |
| 4. Places and roads | put `indonesia-latest.osm.pbf` from Geofabrik in `data/reference/`, then `hargawajar osm` | local index |
| 5. Features | `hargawajar features` | `data/features.parquet` |
| 6. Train | `hargawajar train` | both models and their test results in `data/model/` |
| 7. Web app | `hargawajar serve` | http://127.0.0.1:8000 |

- `hargawajar status` shows what has been collected.
- Training takes about 1.5 hours on a CPU. Test results newer than the feature table are reused; after
  changing model code, use `hargawajar train --fresh`.
- The other four portals and the remaining map layers come from the scripts in `scripts/lake/`.
  Features whose data is missing are left empty.
- `python scripts/readme_figures.py` redraws the charts on this page from your own results.
- With Claude credentials (`ant auth login` or `ANTHROPIC_API_KEY`), the app writes its explanation with
  Claude. Without them it uses a template.

### Code map

| Path | Purpose |
|---|---|
| `src/hargawajar/scrape/` | one adapter per portal |
| `src/hargawajar/clean.py`, `sources.py`, `rules.py` | cleaning, merging portals, reading ad text |
| `src/hargawajar/geo/` | location features |
| `src/hargawajar/model/` | LightGBM, graph network, evaluation, prediction |
| `src/hargawajar/api.py`, `web/` | web app |
| `scripts/` | experiments, README figures, data downloads |

Some Indonesian words remain in the code on purpose: they are the text the program has to recognise in
ads, portal addresses and official datasets.

## Data licences

Check each source's terms before using this commercially.

- Map data © OpenStreetMap contributors (ODbL).
- Non-commercial only: Meta Relative Wealth Index (switch it off with `HARGAWAJAR_NO_NC=1`), Ookla, GEM
  and GADM.
- No stated licence: the Jakarta land value zones, published by the province through Jakarta Satu.
- Not collected, because the owners bar AI use: the national land agency's land value zones (Bhumi)
  and the disaster agency's InaRISK.

### Crawling rules

Only pages allowed by `robots.txt`, a delay between requests, an honest User-Agent, and a full stop when
a site refuses. Names of agents, phone numbers and emails are not stored, and any that appear inside a
description are masked.
