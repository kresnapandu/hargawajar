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
| Training data | 42,037 cleaned listings from five portals |
| Typical error (median) | 24.1% for sale, 22.8% for rent |
| Best and worst segment | apartments for rent 17.3%, land for rent 54.3% |
| Price range | contains the asking price about 80% of the time |
| Method | average of LightGBM and a graph neural network |

Contents: [Insights](#insights) · [Method](#method) · [Accuracy](#accuracy) · [Data](#data) · [Limitations](#limitations) ·
[Run it yourself](#run-it-yourself) · [Licences and crawling rules](#data-licences)

## Insights

**What makes a place expensive is not what makes it rise.** Prices are highest where people, food, offices and malls are. They rose a little
faster in cheap areas at the edge that are still being built: +3.9% a year in the fastest-growing fifth, against +0.7% elsewhere and about
2.8% inflation. For houses that difference is not visible.

[![Two maps of Greater Jakarta: house prices are highest in the centre, building growth is highest at the edge](docs/insight-map.svg)](docs/INSIGHTS.md)

[![Dot chart: price difference linked to each location trait, for land and houses](docs/insight-level.svg)](docs/INSIGHTS.md)

**[Read all the insights](docs/INSIGHTS.md)**: price growth by type, the official index, and why "many people, few new buildings" is not a proven signal.

## Method

![Animated diagram: five data sources are cleaned into features, go through two models, and are averaged into a price range](docs/pipeline.svg)

### 1. Collect and clean

Ads from the portals use different words for the same thing, so certificates, furnishing and place
names are first mapped to one vocabulary. Then `clean.py` removes duplicates and implausible prices,
and corrects rents that are labelled monthly but are clearly yearly. An ad that appears on two portals
is counted once. All rents are stored per year. If the price field of an ad equals the price per m² or per are
quoted in its text, it is multiplied by the area (43 land ads).

**Locations from the ad text.** Most ads give only a district or village point. `geo/names.py` looks for estate,
building and street names from Overture Maps in the text, and moves the ad there if the name points to one place nearby.
About 8,500 ads were moved. On ads with a known pin, the median distance to the true place fell from about 1.4 km to 0.6 km
where only the district was known.

### 2. Describe each property with 86 features

| Group | Examples | Source |
|---|---|---|
| Property | land and building area, bedrooms, floors, electricity, certificate, furnishing | listing |
| From the ad text | road access, condition, corner lot, gated cluster, pool, frontage, building age, farmland, luxury finish, beachfront, subsidised | keyword rules in `rules.py` and `adtext.py` |
| Nearby places | distance to schools, hospitals, malls, stations; number of shops and offices within 1 and 3 km | OpenStreetMap |
| Access | nearest road class, distance to main roads, toll gates and the city centre | OpenStreetMap |
| Growth | built-up area 1985-2015, building growth 2016-2023 | satellite: WSF-Evolution, Google Open Buildings |
| People and income | population density and growth, relative wealth, night lights, 2026 minimum wage | WorldPop, Meta, government figures |
| Official land value | zone value at the point and around it | Jakarta only (ZNT, the official land value zones) |
| Neighbourhood price | median price per m² of the 15 nearest listings of the same type, never including itself | listings |
| Estate price | median price per m² of other ads that name the same estate or building | listings |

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

### 5. Deduct risk

Asking prices hardly react to flood risk. Among ads within the same 5 km square, those in a river flood
zone are not measurably cheaper (+2.5%, 95% interval -2.2% to +7.4%), and those in neighbourhoods surveyed
as flood prone differ by -1.0% (-5.0% to +3.2%). Adding 24 hazard and nuisance features did not make the model more
accurate either (LightGBM alone, December 2026: 25.3% against 25.4% median error, and 28.9% both ways in new areas).

So the model is left as it is, and the app shows a second price **after risk deduction**:

| Situation | Deduction | Plausible range | Source |
|---|---:|---:|---|
| A severe flood, landslide, tsunami or sinking-ground hazard | 12.2% | 3.7% to 20.5% | [Greater Jakarta, 15,758 properties](https://jppipa.unram.ac.id/index.php/jppipa/article/view/12717) |
| A moderate flood hazard | 4.6% | 0% to 12.2% (assumed) | [37 studies worldwide](https://eprints.lse.ac.uk/86458) |

Only the worst hazard counts; deductions are not added up. **This is an assumption from published studies,
not something measured in these ads.** Which hazard gets which deduction is our own choice. Earthquake, volcano, power lines, landfill, industry, railway,
airport, cemetery and quarry are shown as risks without a deduction. Ads near power lines (-4.1%) and industry
(-3.2%) are cheaper, but the comparison with nearby ads already carries most of that into the estimate.

### 6. The two main answers

**Is it overpriced?** Enter the asking price and the app places it among similar ads: above 90% of them is
"overpriced", 75-90% "on the expensive side". On held-out ads these percentages are accurate (90.0% of sale ads
fall below the predicted 90% mark; 88.5% in new areas). As evidence it lists the most similar ads, each also adjusted to the size and location of
your property, and says what might justify a higher price. It compares with *ads*, which can all be too high.

**How may the value grow?** `outlook.py` compares 18,921 dated sale ads (2020-2026) within the same district,
after removing size, quality and access effects:

| | Change per year | Extra per step in local development |
|---|---:|---:|
| House | +1.9% | +0.2 points |
| Apartment | +0.3% | +1.2 points |
| Shophouse | +0.5% | +1.0 points |
| Land | +1.1% | +1.2 points |

One step is one standard deviation of a score built from new buildings, population and night lights. Across all types, asking
prices rose faster where development was faster (+0.9 points a year per step, 95% interval 0.3 to 1.6). **For houses
alone this is not visible** (+0.2, -0.6 to +0.9), and the app says so. In an earlier test on cities left out of the fit, real differences were
0.67 (±0.47) of the predicted ones, so the effect is reduced by that factor. The range shown also includes how much growth
changed between five-year periods in Bank Indonesia's price index, and is therefore wide: about ±3.6 points a year.

**New toll roads and stations** (under construction or planned, from OpenStreetMap) are listed for information only. After 42 past
openings, prices within 3 km rose 4.2% more than farther away (95% interval 0.0% to 8.6%), but only 1.1% within 2 km
(-5.9% to 8.6%). That is too weak to add to the projection. `scripts/projects_effect.py` repeats the measurement.

A price below the estimate is not counted as a gain, because a cheap property often has a hidden reason.
Rent is shown before costs. This is a projection, not investment advice. `scripts/growth_effect.py` shows the
underlying measurements.

### 7. Buy or rent, and where

**Buy or rent?** For a home for sale, the app compares what a buyer and a renter own after the chosen number of years. The renter
puts the same cash into a bank deposit. Down payment, mortgage rate and years can be changed. The defaults:

| Item | Value | Basis |
|---|---|---|
| Mortgage | 20% down, 20 years, 11% floating | [BCA, November 2026](https://finansial.bisnis.com/read/20261125/90/2024398/bunga-kpr-floating-november-2026-bca-11-bank-lain-hingga-135); other banks up to 13.5% |
| Bank deposit | 5.3% before 20% tax | [Bank Indonesia, November 2026](https://keuangan.kontan.co.id/news/bi-catat-bunga-kredit-stabil-suku-bunga-deposito-terus-meningkat) |
| Transfer tax (BPHTB) | 5% above Rp 80 million | [law 1/2022](https://news.ddtc.co.id/uu-hkpd-revisi-aturan-npoptkp-tanah-dan-atau-bangunan-ini-rinciannya-35545); some regions exempt more |
| Notary 1%, bank fees 1% of the loan, upkeep 1% and land tax 0.1% a year, agent 2% on sale | | assumptions |

**Opportunity map** (`/opportunity`): values the same reference property in every district with at least five ads, so that
districts differ by location and not by what is on offer. It can be coloured by projected growth, rent yield or price, and
filtered by budget, number of ads and hazards.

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
LightGBM by about 1.1 percentage points in both tests (95% intervals: 0.9 to 1.3 and 0.9 to 1.4).
Graph network training is not exactly repeatable, so the gain differs a little between runs.

![Bar chart of median error by property type](docs/accuracy-by-type.svg)

![Line chart: share of estimates within a given distance of the asking price](docs/error-distribution.svg)

![Density charts of estimate against asking price for sale and rent](docs/estimate-vs-asking.svg)

**What the ad text added.** Better locations, estate names and text flags cut the median error from 24.4% to 23.6% on the same
41,996 ads (95% interval of the change: -1.0 to -0.6 points). Apartments for sale gained most (22.1% to 19.4%), land little
(37.0% to 36.5%). In new areas the change is not clear (28.0% to 27.8%, -0.4 to +0.1 points). `scripts/ablate_text.py`
tests each part separately.

The estimates follow asking prices across a very wide span, from tens of millions to more than a
hundred billion rupiah. At the extremes they lean towards the middle: the cheapest 5%
of ads are typically estimated 51% (sale) or 61% (rent) too high, and the most expensive 5% are estimated
35% or 39% too low.

![Bar chart: share of asking prices inside the predicted range, by property type](docs/range-coverage.svg)

<details>
<summary>All numbers in a table (final averaged model)</summary>

| | Listings | Median error, random | Within ±20%, random | Median error, new areas | Within ±20%, new areas |
|---|---:|---:|---:|---:|---:|
| **For sale, all** | 25,723 | 24.1% | 43% | 28.5% | 36% |
| House | 10,875 | 20.4% | 49% | 23.8% | 43% |
| Apartment | 4,419 | 19.4% | 51% | 27.3% | 38% |
| Shophouse | 4,842 | 28.8% | 36% | 31.1% | 34% |
| Land | 5,587 | 36.5% | 29% | 41.5% | 25% |
| **For rent, all** | 16,314 | 22.8% | 45% | 26.8% | 39% |
| House | 5,669 | 20.6% | 49% | 22.8% | 45% |
| Apartment | 3,952 | 17.3% | 56% | 23.2% | 44% |
| Shophouse | 5,036 | 25.7% | 40% | 29.3% | 36% |
| Land | 1,657 | 54.3% | 18% | 59.8% | 16% |

</details>

### Compared with seized and auctioned property

Because ads can be overpriced, a sample of 2,768 seized properties with an ad within 5 km was compared with
the model (collected December 2026, never used for training). The number is the price divided by the
model's estimate before any risk deduction.

| Price | Properties | Median | 95% interval |
|---|---:|---:|---:|
| Highest bid, state auction | 590 | 0.39 | 0.37 to 0.41 |
| Current price, all sources (almost all auction reserves) | 2,178 | 0.59 | 0.57 to 0.61 |
| Direct sale by a bank: CIMB Niaga | 25 | 1.04 | 0.79 to 1.10 |
| Direct sale by a bank: banks on Rumah123 | 46 | 0.76 | 0.66 to 0.97 |
| Direct sale by a bank: Bank Jatim, located by district only | 100 | 0.70 | 0.55 to 0.89 |

The two rank properties in a similar order (rank correlation 0.75). The gap is not simply the model's
error: auctions are forced sales, reserves are cut when nobody bids, and these buildings are often occupied
or in poor condition, which the data does not show. Building area is also unknown for most sold houses;
where it is known, sold houses have a median of 0.42 (38 properties). Only 993 of 6,561 closed lots
had a bid, usually at the reserve price. Direct sales are the closest to a normal sale, but there are few
of them and the banks differ. `scripts/compare_seized.py` repeats the comparison.

For sales, the app therefore shows three prices side by side: the asking price in ads, a rough direct-sale price
(houses 0.85 and shophouses 0.95 of the estimate) and the usual auction range. Where fewer than 15 properties
are known, such as direct sales of land and apartments, it says so instead of giving a number. The shares are
fixed values in `benchmarks.py` and should be measured again after retraining.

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
- **"No risk found" does not mean safe.** The river flood map covers only rivers that drain more than about
  500 km² and ignores embankments. Local surveys fill that gap in parts of Jakarta, Bekasi and
  Semarang; elsewhere, street flooding after rain is not known.
- **Growth is measured from ads, not resales.** Few ads date from before 2023, old ads that are still online may be
  the overpriced ones, and planned roads or railways are listed but do not
  change the projection.
- **Population growth per district is unreliable.** Two WorldPop releases disagree completely, and the older one is one of the seven parts of
  the growth score ([details](docs/INSIGHTS.md#why-this-is-hard-to-test)).
- **Land is hard.** The median error is 36.5% for sale and 54.3% for rent. Zoning, road frontage and land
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
| | `python -m hargawajar.geo.names` and `python -m hargawajar.geo.projects` | place names (needs Overture Maps from `scripts/lake/`) and new roads and railways |
| 5. Features | `hargawajar features` | `data/features.parquet` |
| 6. Train | `hargawajar train` | both models and their test results in `data/model/` |
| | `python -m hargawajar.outlook` | refits only the growth projection (also part of step 6) |
| | `python -m hargawajar.opportunity` | rebuilds only the opportunity map (also part of step 6) |
| 7. Web app | `hargawajar serve` | http://127.0.0.1:8000 |

- `hargawajar status` shows what has been collected.
- Training takes about 1.5 hours on a CPU. Test results newer than the feature table are reused; after
  changing model code, use `hargawajar train --fresh`.
- The other four portals and the remaining map layers come from the scripts in `scripts/lake/`.
  Features whose data is missing are left empty.
- `python scripts/readme_figures.py` redraws the charts on this page from your own results, except the two under Insights
  (`scripts/insight_figures.py`, see [INSIGHTS.md](docs/INSIGHTS.md#method-and-limits)).
- With Claude credentials (`ant auth login` or `ANTHROPIC_API_KEY`), the app writes its explanation with
  Claude. Without them it uses a template.

### Code map

| Path | Purpose |
|---|---|
| `src/hargawajar/scrape/` | one adapter per portal |
| `src/hargawajar/clean.py`, `sources.py`, `rules.py`, `adtext.py` | cleaning, merging portals, reading ad text |
| `src/hargawajar/geo/` | location features, place names, new projects |
| `src/hargawajar/outlook.py`, `opportunity.py`, `buyrent.py` | growth projection, opportunity map, buy or rent |
| `src/hargawajar/model/` | LightGBM, graph network, evaluation, prediction |
| `src/hargawajar/api.py`, `web/` | web app |
| `scripts/` | experiments, README figures, data downloads |

Some Indonesian words remain in the code on purpose: they are the text the program has to recognise in
ads, portal addresses and official datasets.

## Data licences

Check each source's terms before using this commercially.

- Map data and neighbourhood flood surveys © OpenStreetMap contributors (ODbL).
- Non-commercial only: Meta Relative Wealth Index (switch it off with `HARGAWAJAR_NO_NC=1`), Ookla, GEM
  and GADM.
- No stated licence: the Jakarta land value zones, published by the province through Jakarta Satu.
- Not collected, because the owners bar AI use: the national land agency's land value zones (Bhumi)
  and the disaster agency's InaRISK.

### Crawling rules

Only pages allowed by `robots.txt`, a delay between requests, an honest User-Agent, and a full stop when
a site refuses. Names of agents, phone numbers and emails are not stored, and any that appear inside a
description are masked.
