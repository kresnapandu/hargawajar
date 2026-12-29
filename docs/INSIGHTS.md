# What makes Indonesian property expensive, and what makes it rise

These are two different questions with two different answers. **Busy, dense, well-connected places are expensive. The places
that rise faster are cheap, far from the centre and still being built, and even there the rise is modest.**

![Two maps of Greater Jakarta: house prices are highest in the centre, building growth is highest at the edge](insight-map.svg)

> Everything here comes from *asking* prices in public ads and shows which things go together, not what causes what.
> It is not investment advice.

| Question | Answer | How sure? |
|---|---|---|
| What goes with a high price? | People, food, offices, malls, universities, tall buildings | Strong |
| Where does location matter most? | Land, much more than houses | Strong |
| Do fast-growing areas rise faster? | Yes on average: +3.9% a year against +0.7% elsewhere | Moderate; not visible for houses |
| Is that rise dramatic? | No. Inflation is about 2.8% a year | Moderate |
| Do more people and few new buildings push prices up? | Not confirmed | Weak data on population |

Contents: [Price level](#1-what-makes-a-place-expensive) · [Location and land](#2-location-matters-most-for-land) ·
[Price growth](#3-growing-places-rise-faster-but-not-dramatically) · [By type](#4-for-houses-the-difference-disappears) ·
[Official index](#5-the-official-index-points-the-other-way) · [People against buildings](#6-people-against-buildings) ·
[Method and limits](#method-and-limits)

## 1. What makes a place expensive

![Dot chart: price difference linked to each location trait, for land and houses](insight-level.svg)

Each row compares the better-placed quarter of locations with the worse-placed quarter in the same city, for a property of the same
size and quality, after accounting for distance to the centre, density, wealth and night light.

- **Land reacts about twice as strongly as houses**, and far more to density and night light.
- **Hospitals, markets, stations and schools hardly matter** once the rest is known.
- **Flood zones show no clear discount.** The risk seems to be missing from asking prices.
- **Areas being built up faster are cheaper**, not more expensive.

The traits overlap: a busy place is usually also dense and close to a mall. The percentages cannot be added up.

## 2. Location matters most for land

![Bar chart: knowing the location cuts the error from 59 to 42 percent for land and from 29 to 24 percent for houses](insight-location-error.svg)

Knowing everything about the location removes about a quarter of the error for land, and a sixth for houses. Leaving out any single
group of traits barely changes the result, because the groups tell the same story in different ways.

## 3. Growing places rise faster, but not dramatically

![Chart: yearly price change, distance to the centre and price level for five groups of areas by growth](insight-growth.svg)

- Only the fastest-growing fifth stands out: **+3.9% a year** (95% range 1.9 to 5.8), roughly one point above inflation.
- Those areas are far out (12 km against 3.5 km) and cheap (Rp 6.4 against 17.7 million per m²).
- There is no jump at the extreme: the top 5% of areas rose 2.3% a year (-0.9 to 5.5).
- Being near a mall, office or bank does **not** go with a faster rise. Those places are already expensive.

## 4. For houses, the difference disappears

![Dot chart: yearly price change in slow and fast growing areas for each property type](insight-types.svg)

Houses rose about 1.8% to 1.9% a year in both kinds of area. The gap seen across all types comes from the other types, mostly land and
apartments, and the land figures are very uncertain.

## 5. The official index points the other way

![Scatter chart: cities that are built up faster have slower growth in the Bank Indonesia new house price index](insight-bank-index.svg)

In Bank Indonesia's index for *new* houses, cities that are built up faster show *slower* price growth. New supply holding prices down
would explain this, but the next test did not confirm that idea.

## 6. People against buildings

The idea: where many people arrive and little is built, homes become scarce and prices should rise fastest.

![Dot chart: yearly price change for four kinds of district by arrivals and new buildings](insight-people-buildings.svg)

**It is not confirmed.** Districts where buildings are scarce (+2.6%) did no better than districts where both grow fast (+3.0%). With
both measured together, one standard deviation more arrivals goes with +0.6 points a year (±0.8) and more buildings with +0.4 (±0.9);
neither can be told apart from zero.

Land in scarce districts looks promising (+8%), but the result is fragile:

| Check | Extra yearly rise of land in scarce districts |
|---|---:|
| Buildings measured by number | +7.4 points (±6.0) |
| Buildings measured by built-up area | +1.2 points (±5.7) |
| Plots under 1,000 m² only | +2.7 points (±5.8) |
| Plots from 1,000 m², only 190 ads | +22.0 points (±15.4) |

When districts were shuffled at random, some property type showed a result this strong 11% of the time.

### Why this is hard to test

![Histograms: one WorldPop release gives every district nearly the same growth, the older one gives a wide spread](insight-population-data.svg)

Population growth per district is not reliably known. The 2025 WorldPop release gives nearly every district the same rate, and the older
release does not agree with it or with official moves. The test above therefore uses official arrivals and departures, but only from
early 2020. It could have found a large effect; one below about 1 point a year could have been missed.
A fair retest needs official population counts per district for several years.

## Method and limits

- **Price level**: 25,511 sale ads from five portals. Log price is explained by size, building traits and location, comparing only within a city.
- **Price growth**: 18,921 dated Pinhome ads, 2020-2026, compared only within the same district, with size, quality and access removed.
- **Ranges** are 95% intervals that allow for ads in the same district being alike.
- **Building growth**: satellite estimates inside the district boundary, 2016-2023. The later years overlap the ads, so this describes the
  past and is not a tested forecast.
- **Old ads still online** may be the overpriced ones, and few ads date from before 2023.
- **Many traits were tested**, so a single striking number can be luck. Section 6 shows an example.

Repeat it with your own data. The village file is the 2020 release listed in `scripts/lake/admin_public_boundaries_github.py`, unzipped.

```
python scripts/price_drivers.py level land            # also house, shophouse, apartment
python scripts/price_drivers.py groups land           # also house
python scripts/price_drivers.py growth sale
python scripts/growth_extremes.py > data/analysis/growth_extremes.txt
python scripts/supply_demand_build.py <village file>.gpkg
python scripts/supply_demand.py sale
python scripts/supply_demand_checks.py
python scripts/insight_figures.py
```

Sources: Google Open Buildings 2.5D Temporal (CC BY 4.0), WorldPop (CC BY 4.0), © OpenStreetMap contributors (ODbL), Bank Indonesia, civil
registry counts of the Ministry of Home Affairs, district borders by cahya dsn (MIT).
