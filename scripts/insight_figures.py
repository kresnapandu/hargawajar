"""Draws the pictures of docs/INSIGHTS.md (docs/insight-*.svg) from the result tables in data/analysis/.

  python scripts/price_drivers.py level|groups|growth ...   python scripts/growth_extremes.py > data/analysis/growth_extremes.txt
  python scripts/supply_demand_build.py ...                 python scripts/supply_demand.py sale
  python scripts/insight_figures.py
Every mark is a computed result, except the small people-and-buildings symbols, which only name the four groups.
"""
from html import escape

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from hargawajar.config import DATA, FEATURES_PARQUET
from readme_figures import AQUA, BLUE, GRID, HALO, INK, MUTED, ORANGE, Svg
from supply_demand import rates

A = DATA / "analysis"
IN = "@keyframes in{from{opacity:0}}.i{animation:in .7s ease-out both}"
GROW = "@keyframes gx{from{transform:scaleX(0)}}.x{transform-box:fill-box;transform-origin:left;animation:gx .9s cubic-bezier(.2,.8,.2,1) both}"
delay = lambda s: f'style="animation-delay:{s:.2f}s"'


def interval(s, x, y, lo, hi, c, vertical=False, r=6, d=0.0):
    """Estimate with its 95% range."""
    a = (x, lo, x, hi) if vertical else (lo, y, hi, y)
    s.line(*a, c, 5, f'stroke-linecap="round" opacity=".3" class="i" {delay(d)}')
    s.circle(x, y, r, c, f'stroke="#fff" stroke-width="2" class="i" {delay(d)}')


# ------------------------------------------------------------------ hero: two maps of Greater Jakarta
NIGHT, NIGHT_INK, NIGHT_MUTED, EMPTY = "#0f1520", "#f2f5fa", "#9aa7ba", "#232c3b"
BLUES = ["#12305c", "#17498a", "#2370cd", "#519ced", "#9dc8f7", "#e3f0fe"]
FIRES = ["#4a2415", "#7d3516", "#b84c18", "#f47230", "#ffa66f", "#ffe3cf"]


def maps():
    west, south, east, north = 106.38, -6.68, 107.30, -5.93
    v = gpd.read_parquet(DATA / "lake/admin_public/village_polygons.parquet", columns=["district_code", "district", "geometry"])
    v = v.cx[west:east, south:north]
    v = v[v.district_code.str[:2].isin(["31", "32", "36"])]
    g = v.assign(geometry=v.make_valid()).dissolve("district_code").reset_index()
    g["geometry"] = shapely.coverage_simplify(g.geometry.to_numpy(), .0016)
    g["geometry"] = g.geometry.intersection(shapely.box(west, south, east, north))
    a = rates()
    f = pd.read_parquet(FEATURES_PARQUET, columns=["source", "listing_type", "property_type", "city", "district", "ppm2"])
    f = f[f.source.ne("znt") & f.listing_type.eq("sale") & f.property_type.eq("house")].merge(a[["city", "district", "district_code"]], on=["city", "district"])
    p = f.groupby("district_code").ppm2.agg(["median", "size"])
    g = g.merge((p["median"].where(p["size"] >= 5) / 1e6).rename("price"), left_on="district_code", right_index=True, how="left")
    g = g.merge(a.drop_duplicates("district_code")[["district_code", "B_built"]], on="district_code", how="left")
    both = g.dropna(subset=["price", "B_built"])
    rho = both.price.corr(both.B_built, method="spearman")
    print("map districts", len(g), "with price", g.price.notna().sum(), "rank correlation", round(rho, 2))

    W, H, w = 1000, 640, 452
    kx = w / (east - west); ky = kx / np.cos(np.radians(6.3)); h = (north - south) * ky
    s = Svg(W, H, "", css=IN, label="Two maps of Greater Jakarta by district. Left: house prices per square metre are highest in the centre. "
            "Right: built-up area grows fastest at the edge.")
    s.parts.clear()
    s.rect(.5, .5, W - 1, H - 1, NIGHT, 14)
    s.text(36, 50, "Expensive places are not the growing ones", 26, NIGHT_INK, weight=700)
    s.text(36, 77, "Greater Jakarta by district. Prices glow in the centre, new building glows at the edge.", 14.5, NIGHT_MUTED)
    mon = (106.8272, -6.1754)
    panels = [(36, "price", BLUES, [5, 10, 15, 20, 30], "What a house costs", "median asking price, million rupiah per m²", "{:g}"),
              (W - 36 - w, "B_built", FIRES, [.5, 1, 2, 3, 4], "How fast it is being built up", "yearly growth of built-up area, 2016-2023", "{:g}%")]
    for x0, col, ramp, cuts, head, sub, fmt in panels:
        y0 = 150
        X, Y = lambda lon: x0 + (lon - west) * kx, lambda lat: y0 + (north - lat) * ky
        s.text(x0, 116, head, 16.5, NIGHT_INK, weight=650); s.text(x0, 136, sub, 13, NIGHT_MUTED)
        for r in g.itertuples():
            if r.geometry.is_empty:
                continue
            val = getattr(r, col); c = EMPTY if pd.isna(val) else ramp[int(np.searchsorted(cuts, val, side="right"))]
            d, first = "", x0 == 36
            for poly in getattr(r.geometry, "geoms", [r.geometry]):
                if poly.geom_type == "Polygon" and poly.area > 2e-6:
                    q = np.asarray(poly.exterior.coords)[:-1]
                    d += "M" + "L".join(f"{X(lo):.1f},{Y(la):.1f}" for lo, la in q) + "Z"
            q = r.geometry.centroid; far = np.hypot(q.x - mon[0], q.y - mon[1])
            if d:
                label = f"{r.district}: " + ("no data" if pd.isna(val) else fmt.format(round(val, 1)))
                shape = f'<path id="d{r.Index}" d="{d}"/>' if first else f'<use href="#d{r.Index}" x="{x0 - 36}"/>'
                s.add(f'<g fill="{c}" stroke="{NIGHT}" stroke-width=".8" stroke-linejoin="round" class="i" {delay(.2 + far * 3.2)}><title>{escape(label)}</title>{shape}</g>')
        for name, lon, lat, dy in (("Central Jakarta", *mon, -9), ("Bogor", 106.797, -6.597, -9), ("Tangerang", 106.632, -6.178, -9), ("Bekasi", 106.992, -6.238, -9), ("Depok", 106.83, -6.40, -9)):
            s.circle(X(lon), Y(lat), 2.8, "#fff", f'stroke="{NIGHT}" stroke-width="1.2"')
            s.text(X(lon), Y(lat) + dy, name, 12, "#fff", "middle", 600, f'style="paint-order:stroke" stroke="{NIGHT}" stroke-width="3.5" stroke-linejoin="round"')
        yl = y0 + h + 24; step = 46
        for i, c in enumerate(ramp):
            s.rect(x0 + i * step, yl, step - 2, 10, c, 2)
            if i:
                s.text(x0 + i * step - 1, yl + 27, fmt.format(cuts[i - 1]), 12, NIGHT_MUTED, "middle")
        s.rect(x0 + 6 * step + 22, yl, 14, 10, EMPTY, 2); s.text(x0 + 6 * step + 42, yl + 9.5, "fewer than 5 ads" if col == "price" else "no data", 12, NIGHT_MUTED)
    s.h = int(150 + h + 24 + 27 + 48); s.parts[0] = f'<rect x="0" y="0" width="{W}" height="{s.h}" rx="14" fill="{NIGHT}"/>'
    s.text(36, s.h - 20, "Asking prices from ads, 2020-2026. Building growth from Google Open Buildings 2.5D Temporal (satellite).", 11.5, NIGHT_MUTED)
    s.save("insight-map.svg")
    return rho, len(both)


# ------------------------------------------------------------------ what makes a place expensive
def level():
    t = {k: pd.read_csv(A / f"level_{k}.csv").set_index("trait") for k in ("land", "house")}
    rows = [("pop_density", "More people per km²"), ("ntl_2024", "Brighter at night"), ("n_food_1km", "More places to eat within 1 km"), ("height_idx_1km", "Taller buildings around"),
            ("dist_university_km", "Closer to a university"), ("n_office_1km", "More offices within 1 km"), ("dist_mall_km", "Closer to a mall"), ("dist_toll_km", "Closer to a toll gate"),
            None, ("dist_hospital_km", "Closer to a hospital"), ("dist_market_km", "Closer to a market"), ("dist_station_km", "Closer to a station"), ("dist_school_km", "Closer to a school"),
            ("flood_river_m", "In a river flood zone"), None, ("built_growth_3km", "Area being built up faster")]
    s = Svg(920, 730, "People and activity make a place expensive", "Price difference between a well-placed and a poorly placed property in the same city, same size and quality", css=IN)
    s.legend(32, 98, [("Land", ORANGE), ("House", BLUE)]); s.text(190, 98, "Line: 95% range", 13, MUTED)
    x0, k = 290, 9.4; X = lambda v: x0 + (v + 14) * k
    for v in range(-10, 41, 10):
        s.line(X(v), 118, X(v), 678, "#9aa3ad" if v == 0 else GRID, 1.5 if v == 0 else 1); s.text(X(v), 696, f"{v:+d}%" if v else "same price", 12, MUTED, "middle")
    y = 142; heads = iter(["Little or no clear effect", "And the surprise"])
    s.text(32, y - 8, "Clearly more expensive", 12.5, MUTED, weight=650); y += 16
    for i, r in enumerate(rows):
        if r is None:
            y += 12; s.text(32, y, next(heads), 12.5, MUTED, weight=650); y += 24; continue
        s.text(32, y + 4.5, r[1], 14)
        for j, (pt, c) in enumerate((("land", ORANGE), ("house", BLUE))):
            v, lo, hi = t[pt].loc[r[0], ["adjusted", "adjusted_lo", "adjusted_hi"]]
            if r[0].startswith("dist_"):                      # tables say "farther"; the picture says "closer"
                v, lo, hi = (100 * (1 / (1 + q / 100) - 1) for q in (v, hi, lo))
            interval(s, X(v), y - 6 + 12 * j, X(lo), X(hi), c, r=5.5, d=.1 + i * .06)
            if abs(v) > 3 and (lo > 0 or hi < 0):
                s.text(X(hi) + 9 if v > 0 else X(lo) - 9, y - 1.5 + 12 * j, f"{v:+.0f}%", 11.5, INK, "start" if v > 0 else "end", weight=600, extra=HALO)
        y += 34
    s.text(32, 716, f"Better quarter against worse quarter of locations. {t['land'].n.iloc[0]:,} land and {t['house'].n.iloc[0]:,} house ads. Traits overlap, so do not add them up.", 12, MUTED)
    s.save("insight-level.svg")


def location_error():
    s = Svg(920, 330, "Location matters most for land", "Typical error when guessing the price in an area the model has never seen (lower is better)", css=IN + GROW)
    k = 640 / 62; x0 = 150
    for v in range(0, 61, 20):
        s.line(x0 + v * k, 104, x0 + v * k, 268); s.text(x0 + v * k, 288, f"{v}%", 12, MUTED, "middle")
    for i, pt in enumerate(("land", "house")):
        t = pd.read_csv(A / f"groups_{pt}.csv").set_index("set").error; a, b = t["size and building only"], t["everything"]
        y = 112 + i * 82; c = ORANGE if pt == "land" else BLUE
        s.text(32, y + 38, pt.capitalize(), 16, weight=650)
        s.bar(x0, y, a * k, 28, "#cfd6df", f'class="x" {delay(.1 + i * .2)}'); s.bar(x0, y + 32, b * k, 28, c, f'class="x" {delay(.35 + i * .2)}')
        s.text(x0 + 12, y + 19, "size and building only", 12.5, INK); s.text(x0 + 12, y + 51, "with everything about the location", 12.5, INK if pt == "land" else "#fff", weight=600)
        s.text(x0 + a * k + 10, y + 19.5, f"{a:.0f}%", 14, weight=600, extra=HALO); s.text(x0 + b * k + 10, y + 51.5, f"{b:.0f}%", 14, weight=700, extra=HALO)
        s.text(x0 + b * k + 54, y + 51.5, f"{(b / a - 1) * 100:.0f}% error", 12.5, MUTED, extra=HALO)
    s.text(32, 314, "Median error for ads for sale. Whole squares of about 11 km were hidden from the model.", 12, MUTED)
    s.save("insight-location-error.svg")


# ------------------------------------------------------------------ what makes the price rise
def fifths():
    t = pd.read_csv(A / "fifths_sale.csv"); t = t[t.set.eq("all")].reset_index(drop=True)
    s = Svg(920, 640, "Growing places rise faster, but not dramatically", "Ads for sale, split into five equal groups by how fast the surrounding area is growing", css=IN)
    xs = [270 + i * 140 for i in range(5)]
    Y = lambda v: 330 - v * 32
    s.rect(xs[4] - 60, 92, 126, 502, "#fff4ed", 10)
    for v in range(-2, 7, 2):
        s.line(200, Y(v), 892, Y(v), "#9aa3ad" if v == 0 else GRID, 1.5 if v == 0 else 1); s.text(190, Y(v) + 4, f"{v:+d}%" if v else "0", 12, MUTED, "end")
    s.line(200, Y(2.8), 892, Y(2.8), MUTED, 1.5, 'stroke-dasharray="6 4"'); s.text(204, Y(2.8) - 7, "inflation 2.8%", 12, MUTED, extra=HALO)
    s.text(32, 134, "Price change", 14.5, weight=650); s.text(32, 153, "per year, with 95%", 12.5, MUTED); s.text(32, 169, "range", 12.5, MUTED)
    for i, r in t.iterrows():
        c = ORANGE if i == 4 else BLUE
        interval(s, xs[i], Y(r.rate), Y(r.rate - 1.96 * r.se), Y(r.rate + 1.96 * r.se), c, True, 8, .15 + i * .15)
        s.text(xs[i] + 15, Y(r.rate) + 5, f"{r.rate:+.1f}%", 15, INK, weight=700, extra=HALO)
    s.line(32, 420, 888, 420)
    s.text(32, 452, "Distance to the centre", 14.5, weight=650); s.text(32, 470, "black square = city centre", 12.5, MUTED)
    s.text(32, 530, "Price level", 14.5, weight=650); s.text(32, 548, "million rupiah per m²", 12.5, MUTED)
    for i, r in t.iterrows():
        c = ORANGE if i == 4 else BLUE
        u, w = xs[i] - 48, r.km_to_centre * 8
        s.line(u, 468, u + w, 468, c, 3, f'opacity=".45" class="i" {delay(.5 + i * .1)}'); s.rect(u - 5, 463, 10, 10, INK, 2); s.circle(u + w, 468, 5.5, c, 'stroke="#fff" stroke-width="1.5"')
        s.text(xs[i], 450, f"{r.km_to_centre:.1f} km", 13.5, INK, "middle", 650)
        h = r.ppm2_million * 3; s.rect(xs[i] - 22, 556 - h, 44, h, c, 4, f'opacity=".85" class="i" {delay(.6 + i * .1)}'); s.text(xs[i], 550 - h, f"{r.ppm2_million:.1f}", 13.5, INK, "middle", 650)
        s.text(xs[i], 580, ["slowest", "slow", "middle", "fast", "fastest"][i], 13, MUTED, "middle", 600)
    s.text(32, 580, "Growth of the area", 13, MUTED, weight=600)
    s.text(32, 620, f"{t.ads.sum():,} dated ads, 2020-2026, compared within the same district. Growth: new buildings, night light, population and age of the area.", 12, MUTED)
    s.save("insight-growth.svg")


def by_type(rows):
    """Slowest against fastest third for each type; rows come from growth_extremes.py."""
    s = Svg(920, 372, "For houses, a growing area makes no visible difference", "Yearly change in asking price: slowest-growing third of areas against the fastest-growing third", css=IN)
    s.legend(32, 98, [("Slowest third", "#8a94a3"), ("Fastest third", ORANGE)])
    X = lambda v: 480 + v * 32
    for v in range(-8, 13, 4):
        s.line(X(v), 116, X(v), 322, "#9aa3ad" if v == 0 else GRID, 1.5 if v == 0 else 1); s.text(X(v), 342, f"{v:+d}%" if v else "0", 12, MUTED, "middle")
    for i, (pt, a, ae, b, be) in enumerate(rows):
        y = 142 + i * 50; s.text(32, y + 5, pt.capitalize(), 15, weight=600)
        for j, (v, e, c) in enumerate(((a, ae, "#8a94a3"), (b, be, ORANGE))):
            interval(s, X(v), y - 8 + 17 * j, X(v - e), X(v + e), c, r=6.5, d=.15 + i * .15 + j * .1); s.text(X(v + e) + 9, y - 3.5 + 17 * j, f"{v:+.1f}%", 12.5, INK, weight=600, extra=HALO)
    s.text(32, 362, "Lines: 95% range. For land the two ranges are wide, so that gap is only a hint.", 12, MUTED)
    s.save("insight-types.svg")


def bank():
    b = pd.read_csv(A / "bank_indonesia_cities.csv"); m = b.city.eq("JABODEBEK-BANTEN")
    rho, rho2 = (d.built.corr(d.price_yr, method="spearman") for d in (b, b[~m])); print("bank rank correlation", round(rho, 2), "without Greater Jakarta", round(rho2, 2))
    s = Svg(920, 500, "Between cities, the pattern even turns around", "Official price index for new houses (Bank Indonesia) against how fast each city is built up", css=IN)
    X, Y = lambda v: 90 + (v - .8) / 2.3 * 790, lambda v: 410 - v / 2.7 * 300
    for v in (0, .5, 1, 1.5, 2, 2.5):
        s.line(90, Y(v), 880, Y(v), "#9aa3ad" if v == 0 else GRID); s.text(80, Y(v) + 4, f"{v:g}%", 12, MUTED, "end")
    for v in (1, 1.5, 2, 2.5, 3):
        s.text(X(v), 430, f"{v:g}%", 12, MUTED, "middle")
    s.text(485, 454, "growth of built-up area per year, 2016-2023", 12.5, MUTED, "middle"); s.text(90, 98, "price change per year since 2016", 12.5, MUTED)
    k, c = np.polyfit(b.built, b.price_yr, 1); s.line(X(.9), Y(k * .9 + c), X(2.95), Y(k * 2.95 + c), BLUE, 14, 'opacity=".1" stroke-linecap="round"')
    side = {"BANDUNG": (0, 21, "middle"), "SURABAYA": (11, -4, "start"), "SEMARANG": (0, 21, "middle"), "DENPASAR": (0, 21, "middle"), "PALEMBANG": (-11, 5, "end"), "PONTIANAK": (0, -13, "middle"), "MANADO": (13, 5, "start"), "BANDAR LAMPUNG": (0, 21, "middle"), "BATAM": (0, -13, "middle")}
    for i, r in b.sort_values("built").reset_index(drop=True).iterrows():
        j = r.city == "JABODEBEK-BANTEN"; dx, dy, an = side.get(r.city, (11, 5, "start"))
        s.circle(X(r.built), Y(r.price_yr), 7, "#fff" if j else BLUE, f'stroke="{BLUE if j else "#fff"}" stroke-width="2" class="i" {delay(.1 + i * .07)}')
        s.text(X(r.built) + dx, Y(r.price_yr) + dy, "Greater Jakarta (from 2022)" if j else r.city.title(), 12.5, INK, an, extra=HALO)
    s.text(32, 482, f"{len(b)} cities, rank correlation {rho:.2f}. Few cities, so this is a warning sign and not a proof.", 12, MUTED)
    s.save("insight-bank-index.svg")


# ------------------------------------------------------------------ people against buildings
def symbol(s, x, y, people, houses):
    for i in range(3):
        on = i < people; c = ORANGE if on else "#d9dee5"; u = x + i * 17
        s.circle(u, y - 8, 4, c); s.add(f'<path d="M{u - 6},{y + 8}v-4a6,6 0 0 1 12,0v4z" fill="{c}"/>')
    for i in range(3):
        on = i < houses; c = BLUE if on else "#d9dee5"; u = x + 66 + i * 21
        s.add(f'<path d="M{u - 8},{y - 2}L{u},{y - 11}L{u + 8},{y - 2}V{y + 8}H{u - 8}z" fill="{c}"/>')


def supply():
    t = pd.read_csv(A / "supply_demand_groups_sale.csv"); t = t[t.people.eq("P_moves")]
    s = Svg(920, 470, "More people, few new buildings: no clear price boost", "Yearly change in asking price for four kinds of district. If scarcity drove prices, the top row would lead everywhere.", css=IN)
    order = [("people fast, buildings slow", 3, 1, "scarce: many arrive, little is built"), ("people fast, buildings fast", 3, 3, "booming: both grow fast"),
             ("people slow, buildings fast", 1, 3, "ample: much is built, few arrive"), ("people slow, buildings slow", 1, 1, "quiet: both grow slowly")]
    s.rect(24, 134, 872, 66, "#fff4ed", 10)
    for i, (_, p, h, name) in enumerate(order):
        y = 167 + i * 68; symbol(s, 48, y - 8, p, h); s.text(40, y + 21, name, 12.5, MUTED)
    for j, (kind, head, x0, w, lo, hi, ticks) in enumerate((("all", "All types", 290, 150, -2, 5, (0, 4)), ("house", "Houses", 480, 150, -2, 5, (0, 4)), ("land", "Land", 675, 190, -8, 15, (-5, 0, 5, 10)))):
        X = lambda v: x0 + (v - lo) / (hi - lo) * w
        s.text(x0, 112, head, 14.5, weight=650)
        for v in ticks:
            s.line(X(v), 126, X(v), 408, "#9aa3ad" if v == 0 else GRID, 1.5 if v == 0 else 1); s.text(X(v), 426, f"{v:+d}%" if v else "0", 12, MUTED, "middle")
        q = t[t.type.eq(kind)].set_index("group")
        for i, (g, *_n) in enumerate(order):
            r = q.loc[g]; y = 171 + i * 68
            interval(s, X(r.rate), y, X(r.rate - r.half95), X(r.rate + r.half95), INK if i == 0 else "#8a94a3", r=7, d=.15 + i * .12 + j * .1)
            s.text(X(r.rate), y - 14, f"{r.rate:+.1f}%".replace("-0.0", "0.0"), 13, INK, "middle", 650, HALO)
    s.text(32, 454, "Lines: 95% range; land has its own scale. People: official arrivals minus departures, early 2020. Buildings: satellite count, 2016-2023.", 12, MUTED)
    s.save("insight-people-buildings.svg")


def population():
    u = rates().drop_duplicates("district_code"); old, new, mv = u.P_worldpop_old, u.P_worldpop, u.P_moves
    s = Svg(920, 420, "Two maps of the same population disagree", "Yearly population growth of the same districts in two releases of WorldPop, a model-based estimate", css=IN)
    x0, x1, lo, hi = 90, 880, -4, 8; X = lambda v: x0 + (v - lo) / (hi - lo) * (x1 - x0); e = np.arange(lo, hi + .01, .2)
    for v in range(lo, hi + 1, 2):
        s.line(X(v), 100, X(v), 344); s.text(X(v), 364, f"{v:+d}%" if v else "0", 12, MUTED, "middle")
    for base, v, c, head, sub, hh in ((210, new, AQUA, "2025 release, 2015-2023", "nearly every district gets the same rate", 96), (344, old, BLUE, "Older release, 2010-2020", "districts differ widely", 96)):
        n = np.histogram(v.dropna().clip(lo, hi - .001), e)[0]; top = n.max()
        for a, k in zip(e, n):
            if k:
                s.rect(X(a) + .6, base - max(1.5, k / top * hh), X(a + .2) - X(a) - 1.2, max(1.5, k / top * hh), c, 1.5, f'class="i" {delay(.1 + (a - lo) * .06)}')
        s.line(x0, base, x1, base, "#9aa3ad"); s.text(X(3.1), base - 62, head, 14.5, INK, weight=650, extra=HALO); s.text(X(3.1), base - 43, sub, 12.5, MUTED, extra=HALO)
    r = [new.corr(old, method="spearman"), old.corr(mv, method="spearman"), new.corr(mv, method="spearman")]; print("population rank correlations new-old, old-moves, new-moves", np.round(r, 2))
    s.text(32, 396, f"{u.P_worldpop.notna().sum():,} districts, bars scaled to each release. Rank correlation between the two: {r[0]:.2f}, so they share no pattern. End bars include all more extreme values.", 12, MUTED)
    s.save("insight-population-data.svg")


if __name__ == "__main__":
    import re
    maps(); level(); location_error(); fifths()
    text = (A / "growth_extremes.txt").read_text(encoding="utf-8").split("== rent")[0]
    num = r"([-\d.]+) \+-([\d.]+) %/yr"
    by_type([(pt, *map(float, re.search(pt + r"\s+slow third.*?" + num + ".*?" + num, text).groups())) for pt in ("house", "land", "shophouse", "apartment")])
    bank(); supply(); population()
