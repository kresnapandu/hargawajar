"""Draws the README illustrations (docs/*.svg) from the cross-validation results and feature table.

  python scripts/readme_figures.py

Charts use real held-out predictions. The pipeline and GNN pictures are schematic and say so.
Animations are plain CSS, so they play inside GitHub's <img> tags and stop for readers who
prefer reduced motion.
"""
from __future__ import annotations

import math
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd

from hargawajar.config import DATA
from hargawajar.geo.villages import TABLE as VILLAGES
from hargawajar.model.common import FEATURES
from hargawajar.model.evaluate import folds, load
from hargawajar.model.train import _calibrate

OUT = Path(__file__).resolve().parents[1] / "docs"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, MUTED, GRID, PALE = "#191919", "#666666", "#e6e6e6", "#f4f6f9"
RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
HALO = 'style="paint-order:stroke" stroke="#fff" stroke-width="5"'     # keeps labels readable on gridlines
TYPES = ["house", "apartment", "shophouse", "land"]


class Svg:
    def __init__(self, w, h, title, subtitle="", css="", label=""):
        self.w, self.h, self.css, self.parts = w, h, css, []
        self.label = label or f"{title}. {subtitle}"
        self.text(32, 42, title, 20, INK, weight=650)
        if subtitle:
            self.text(32, 66, subtitle, 13.5, MUTED)

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, size=13, fill=INK, anchor="start", weight=400, extra=""):
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
                 f'font-weight="{weight}" {extra}>{escape(str(s))}</text>')

    def line(self, x1, y1, x2, y2, stroke=GRID, width=1.0, extra=""):
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                 f'stroke-width="{width}" {extra}/>')

    def rect(self, x, y, w, h, fill, rx=0.0, extra=""):
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" {extra}/>')

    def circle(self, x, y, r, fill, extra=""):
        self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{fill}" {extra}/>')

    def bar(self, x, y, w, h, fill, extra=""):
        """Horizontal bar: square at the baseline, rounded at the data end."""
        r = min(4, w / 2)
        self.add(f'<path d="M{x:.1f},{y:.1f}h{w - r:.1f}q{r},0 {r},{r}v{h - 2 * r:.1f}q0,{r} -{r},{r}h-{w - r:.1f}z" '
                 f'fill="{fill}" {extra}/>')

    def legend(self, x, y, items):
        for name, color in items:
            self.rect(x, y - 10, 12, 12, color, 3)
            self.text(x + 18, y, name, 13, MUTED)
            x += 18 + 7.2 * len(name) + 24

    def save(self, name):
        css = ("text{font-family:-apple-system,'Segoe UI',Helvetica,Arial,sans-serif}" + self.css
               + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}")
        body = "\n".join(self.parts)
        OUT.mkdir(exist_ok=True)
        (OUT / name).write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
            f'height="{self.h}" role="img" aria-label="{escape(self.label, quote=True)}">\n<style>{css}</style>\n'
            f'<rect x="0.5" y="0.5" width="{self.w - 1}" height="{self.h - 1}" rx="14" fill="#ffffff" stroke="#e1e4e8"/>\n'
            f'{body}\n</svg>\n', encoding="utf-8", newline="\n")
        print(name)


def results():
    d, _ = load()
    out = {}
    for how in ("random", "spatial"):
        p = {m: pd.read_parquet(DATA / f"oof_{m}_{how}.parquet").to_numpy() for m in ("lgbm", "gnn")}
        out[how] = {**p, "blend": (p["lgbm"] + p["gnn"]) / 2}
    return d, out


def abs_err(pred, price):
    return np.abs(np.exp(pred[:, 1]) / price - 1)


# ------------------------------------------------------------------ schematic, animated
def pipeline(n_listings):
    s = Svg(920, 470, "How an estimate is made", "Schematic. The final range is a real output of the installed model.",
            css=".f{stroke-dasharray:.1 15;animation:f 1.1s linear infinite}@keyframes f{to{stroke-dashoffset:-15.1}}"
                ".g{animation:g 4s ease-in-out infinite}@keyframes g{0%,100%{opacity:.35}50%{opacity:1}}")

    def box(x, y, w, h, head, body, accent):
        s.rect(x, y, w, h, PALE, 10)
        s.rect(x, y + 10, 4, h - 20, accent, 2)
        s.text(x + 18, y + 24, head, 14, INK, weight=600)
        for i, b in enumerate(body):
            s.text(x + 18, y + 43 + i * 17, b, 12.5, MUTED)

    def flow(x1, y1, x2, y2, color):
        m = (x1 + x2) / 2
        d = f"M{x1},{y1}C{m},{y1} {m},{y2} {x2},{y2}"
        s.add(f'<path d="{d}" fill="none" stroke="{GRID}" stroke-width="2"/>')
        s.add(f'<path class="f" d="{d}" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round"/>')

    inputs = [("Listings", [f"{n_listings:,} ads, 5 portals"]), ("Places and roads", ["OpenStreetMap"]),
              ("Growth from space", ["buildings, 1985 to 2023"]), ("People and income", ["population, lights, wages"]),
              ("Official land values", ["Jakarta zones only"])]
    for i, (h, b) in enumerate(inputs):
        y = 92 + i * 70
        flow(222, y + 28, 270, 260, BLUE)
        box(32, y, 190, 56, h, b, BLUE)
    flow(430, 260, 482, 175, BLUE)
    flow(430, 260, 482, 345, BLUE)
    flow(662, 175, 710, 260, AQUA)
    flow(662, 345, 710, 260, ORANGE)
    box(270, 205, 160, 110, "Clean and describe", ["remove duplicates", "and typing errors,", f"build {len(FEATURES)} features"], BLUE)
    box(482, 130, 180, 90, "LightGBM", ["decision trees: how size,", "place and access set price"], AQUA)
    box(482, 300, 180, 90, "Graph network", ["compares the property", "with nearby listings"], ORANGE)
    s.rect(710, 152, 178, 216, PALE, 12)
    s.text(728, 180, "Average, then", 14, weight=600)
    s.text(728, 198, "calibrate the range", 14, weight=600)
    s.line(728, 252, 870, 252, "#9dc8f7", 8, 'stroke-linecap="round" class="g"')
    s.circle(782, 252, 8, BLUE, 'stroke="#fff" stroke-width="2"')
    s.text(728, 278, "1.04", 12.5, MUTED)
    s.text(782, 234, "1.69", 15, INK, "middle", 650)
    s.text(870, 278, "2.80", 12.5, MUTED, "end")
    s.text(728, 306, "billion rupiah: house for", 12, MUTED)
    s.text(728, 322, "sale in Bintaro, 120 m²", 12, MUTED)
    s.text(728, 338, "of land, 3 bedrooms", 12, MUTED)
    s.save("pipeline.svg")


def gnn():
    s = Svg(920, 470, "How the graph network reads the neighbourhood",
            "Schematic. Thicker line = more attention. Positions and weights are illustrative.",
            css=".p{stroke-dasharray:.1 26;animation:p 1.6s linear infinite}@keyframes p{to{stroke-dashoffset:-26.1}}"
                ".r{transform-box:fill-box;transform-origin:center;animation:r 3.2s ease-out infinite}"
                "@keyframes r{0%{transform:scale(1);opacity:.5}100%{transform:scale(4.2);opacity:0}}")
    rng = np.random.default_rng(4)
    cx, cy = 285, 275
    nodes = []
    for i in range(24):
        same = i < 16
        ang = 2 * math.pi * (i / 16 if same else (i - 16) / 8 + 0.04) + rng.uniform(-.12, .12)
        rad = rng.uniform(75, 170) if same else rng.uniform(120, 172)
        nodes.append((cx + 1.32 * rad * math.cos(ang), cy + .93 * rad * math.sin(ang), same, rad))
    for x, y, same, rad in nodes:
        w = max(1.0, 8.5 * math.exp(-rad / 62)) * (1 if same else .75)
        color = BLUE if same else ORANGE
        s.line(x, y, cx, cy, color, round(w, 1), 'opacity=".28"')
        s.line(x, y, cx, cy, color, round(w + 3.5, 1),
               f'class="p" stroke-linecap="round" style="animation-delay:-{rng.uniform(0, 1.6):.2f}s"')
    for x, y, same, _ in nodes:
        s.circle(x, y, 8, BLUE if same else ORANGE, 'stroke="#fff" stroke-width="2"')
    s.circle(cx, cy, 15, INK, 'class="r"')
    s.circle(cx, cy, 17, INK, 'stroke="#fff" stroke-width="3"')
    s.text(cx, cy + 5, "?", 16, "#fff", "middle", 700)
    x = 580
    s.legend(x, 116, [("16 same type", BLUE), ("8 other types", ORANGE)])
    steps = [("1. Look around", ["Each neighbour gathers a summary of its own", "surroundings. No prices are used here."]),
             ("2. Decide who matters", ["Attention weights come from distance, size", "difference, listing year and location features."]),
             ("3. Read prices", ["The estimate is the weighted average of the", "neighbours' price per m², plus a correction."]),
             ("No peeking", ["A property never sees its own price, not even", "through a neighbour."])]
    for i, (h, b) in enumerate(steps):
        y = 160 + i * 74
        s.text(x, y, h, 14.5, INK, weight=600)
        for j, t in enumerate(b):
            s.text(x, y + 20 + j * 17, t, 13, MUTED)
    s.save("graph-network.svg")


def spatial_cv(d):
    """Real listing positions around Jakarta, coloured by the fold that holds them out."""
    lat0, lat1, lon0, lon1 = -6.45, -6.05, 106.55, 107.05
    box = d.lat.between(lat0, lat1) & d.lon.between(lon0, lon1)
    fold = {}
    for how in ("random", "spatial"):
        f = np.zeros(len(d), int)
        for k, (_, te) in enumerate(folds(d, how)):
            f[te] = k
        fold[how] = f
    # `load` resets the index, so index labels are row positions.
    points = d.loc[box, ["lat", "lon"]].round(3).drop_duplicates()
    keep = points.sample(420, random_state=0).index
    # Negative delays start every fold mid-cycle, so exactly one fold is orange at any time.
    css = f"circle{{fill:#9dc8f7}}.k0{{fill:{ORANGE}}}@keyframes h{{0%{{fill:{ORANGE}}}20%,100%{{fill:#9dc8f7}}}}"
    css += "".join(f".k{k}{{animation:h 10s {k * 2 - 10}s step-end infinite}}" for k in range(5))
    s = Svg(920, 480, "Two ways to test the model",
            "Orange listings are hidden, the model learns from the blue ones, then has to price the orange ones. Five rounds.", css=css)
    w, h = 410, 328
    for i, (how, head, sub) in enumerate((("random", "Random test", "Hidden listings still have close neighbours"),
                                          ("spatial", "New-area test", "Whole squares of about 11 km are hidden"))):
        x0, y0 = 32 + i * 446, 122
        s.text(x0, 96, head, 15, INK, weight=600)
        s.text(x0, 114, sub, 13, MUTED)
        s.rect(x0, y0, w, h, PALE, 8)
        if how == "spatial":
            for g in np.arange(-6.45, -6.0, .1):
                y = y0 + (lat1 - g) / (lat1 - lat0) * h
                if y0 < y < y0 + h:
                    s.line(x0, y, x0 + w, y, "#cfd6df")
            for g in np.arange(106.55, 107.1, .1):
                x = x0 + (g - lon0) / (lon1 - lon0) * w
                if x0 < x < x0 + w:
                    s.line(x, y0, x, y0 + h, "#cfd6df")
        for j in keep:
            la, lo = d.lat.iloc[j], d.lon.iloc[j]
            s.add(f'<circle class="k{fold[how][j]}" cx="{x0 + 5 + (lo - lon0) / (lon1 - lon0) * (w - 10):.1f}" '
                  f'cy="{y0 + 5 + (lat1 - la) / (lat1 - lat0) * (h - 10):.1f}" r="3.6"/>')
    s.text(32, 468, "A sample of 420 real listing positions around Jakarta, with the folds used in the evaluation.", 12, MUTED)
    s.save("cross-validation.svg")


# ------------------------------------------------------------------ charts from held-out predictions
def model_accuracy(d, res):
    s = Svg(920, 420, "Averaging two models beats either one",
            "Median error on held-out listings (lower is better)")
    s.legend(32, 98, [("LightGBM", AQUA), ("Graph network", ORANGE), ("Average of both", BLUE)])
    x0, scale = 190, 640 / 32
    for v in range(0, 31, 10):
        s.line(x0 + v * scale, 118, x0 + v * scale, 378)
        s.text(x0 + v * scale, 398, f"{v}%", 12, MUTED, "middle")
    y = 124
    for how, where in (("random", "random test"), ("spatial", "new areas")):
        for lt in ("sale", "rent"):
            m = (d.listing_type == lt).to_numpy()
            s.text(32, y + 24, "For sale" if lt == "sale" else "For rent", 14, weight=600)
            s.text(32, y + 41, where, 12.5, MUTED)
            for i, (k, c) in enumerate((("lgbm", AQUA), ("gnn", ORANGE), ("blend", BLUE))):
                v = 100 * np.median(abs_err(res[how][k][m], d.price[m].to_numpy()))
                s.bar(x0, y + i * 18, v * scale, 16, c)
                s.text(x0 + v * scale + 8, y + i * 18 + 12.5, f"{v:.1f}%", 12, INK,
                       weight=650 if k == "blend" else 400, extra=HALO)
            y += 65
    s.save("accuracy-models.svg")


def by_type(d, res):
    s = Svg(920, 372, "Homes are easiest to price, land is hardest", "Median error of the final model by property type")
    s.legend(32, 98, [("Random test", BLUE), ("New areas", ORANGE)])
    scale = 280 / 60
    for i, lt in enumerate(("sale", "rent")):
        x0 = 130 + i * 446
        s.text(x0, 130, "For sale" if lt == "sale" else "For rent", 14.5, weight=600)
        for v in (0, 20, 40, 60):
            s.line(x0 + v * scale, 142, x0 + v * scale, 326)
            s.text(x0 + v * scale, 346, f"{v}%", 12, MUTED, "middle")
        for j, pt in enumerate(TYPES):
            y = 148 + j * 45
            m = ((d.listing_type == lt) & (d.property_type == pt)).to_numpy()
            s.text(x0 - 10, y + 22, pt.capitalize(), 13, INK, "end")
            for k, (how, c) in enumerate((("random", BLUE), ("spatial", ORANGE))):
                v = 100 * np.median(abs_err(res[how]["blend"][m], d.price[m].to_numpy()))
                s.bar(x0, y + k * 18, v * scale, 16, c)
                s.text(x0 + v * scale + 7, y + k * 18 + 12.5, f"{v:.0f}%", 12)
    s.save("accuracy-by-type.svg")


def error_curve(d, res):
    s = Svg(920, 440, "How often is the estimate close?",
            "Share of held-out listings whose asking price is within a given distance of the estimate (random test)")
    x0, y0, w, h = 80, 100, 640, 280
    X, Y = lambda v: x0 + v / 100 * w, lambda v: y0 + h - v / 100 * h
    for v in range(0, 101, 25):
        s.line(x0, Y(v), x0 + w, Y(v))
        s.text(x0 - 10, Y(v) + 4, f"{v}%", 12, MUTED, "end")
    for v in range(0, 101, 20):
        s.text(X(v), y0 + h + 22, f"±{v}%", 12, MUTED, "middle")
    s.text(x0 + w / 2, y0 + h + 46, "distance between estimate and asking price", 12.5, MUTED, "middle")
    s.line(X(20), y0, X(20), y0 + h, MUTED, 1.5, 'stroke-dasharray="6 4"')
    groups = [("Apartment for rent", BLUE, (d.listing_type == "rent") & (d.property_type == "apartment")),
              ("House for sale", ORANGE, (d.listing_type == "sale") & (d.property_type == "house")),
              ("Land for sale", AQUA, (d.listing_type == "sale") & (d.property_type == "land"))]
    e = abs_err(res["random"]["blend"], d.price.to_numpy())
    for i, (name, c, m) in enumerate(groups):
        v = e[m.to_numpy()]
        q = np.arange(0, 101, 2)
        share = [100 * (v <= t / 100).mean() for t in q]
        s.add(f'<path d="M{" L".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(q, share))}" fill="none" stroke="{c}" '
              'stroke-width="2.5" stroke-linejoin="round"/>')
        at20 = 100 * (v <= .2).mean()
        s.circle(X(20), Y(at20), 5.5, c, 'stroke="#fff" stroke-width="2"')
        s.text(X(20) + (-12 if i == 0 else 12), Y(at20) + (-6 if i == 0 else 16), f"{at20:.0f}%", 13, INK,
               "end" if i == 0 else "start", 650)
        s.circle(748, 122 + i * 26, 5.5, c)
        s.text(762, 126.5 + i * 26, name, 13, INK)
    s.text(748, 214, "Dots: share within ±20%", 12, MUTED)
    s.save("error-distribution.svg")


def predicted_vs_actual(d, res):
    s = Svg(920, 500, "Estimate against asking price",
            "Every held-out listing in the random test. Darker = more listings. On the dashed line, both are equal.")
    size, n = 330, 55
    for i, lt in enumerate(("sale", "rent")):
        m = (d.listing_type == lt).to_numpy()
        lo, hi = (7.5, 11.5) if lt == "sale" else (6.5, 9.7)
        a, p = np.log10(d.price[m].to_numpy()), res["random"]["blend"][m, 1] / math.log(10)
        grid, _, _ = np.histogram2d(a, p, bins=n, range=((lo, hi), (lo, hi)))
        x0, y0 = 104 + i * 446, 112
        s.text(x0, 100, "For sale" if lt == "sale" else "For rent, per year", 14.5, weight=600)
        s.rect(x0, y0, size, size, "#fafbfc")
        c, top = size / n, np.log1p(grid.max())
        for u, v in zip(*np.nonzero(grid)):
            shade = RAMP[min(6, int(np.log1p(grid[u, v]) / top * 7))]
            s.rect(x0 + u * c, y0 + size - (v + 1) * c, c + .15, c + .15, shade)
        s.line(x0, y0 + size, x0 + size, y0, MUTED, 1.5, 'stroke-dasharray="6 4"')
        for e in range(math.ceil(lo), math.floor(hi) + 1):
            t = (e - lo) / (hi - lo) * size
            name = f"{10 ** (e - 6)}M" if e < 9 else f"{10 ** (e - 9)}B"
            s.text(x0 + t, y0 + size + 20, name, 12, MUTED, "middle")
            s.text(x0 - 9, y0 + size - t + 4, name, 12, MUTED, "end")
        s.text(x0 + size / 2, y0 + size + 42, "asking price (rupiah, log scale)", 12.5, MUTED, "middle")
        s.text(x0 - 56, y0 + size / 2, "estimate", 12.5, MUTED, "middle",
               extra=f'transform="rotate(-90 {x0 - 56} {y0 + size / 2})"')
    s.save("estimate-vs-asking.svg")


def calibration(d, res):
    """Share of prices below, inside and above the range, per property type."""
    s = Svg(920, 330, "Is the price range honest?",
            "Share of held-out asking prices that fall inside the low-to-high range. The target is 80%.")
    s.legend(32, 98, [("Random test", BLUE), ("New areas", ORANGE)])
    x0, scale = 150, 640 / 100
    cover = {}
    for lt in ("sale", "rent"):
        m = (d.listing_type == lt).to_numpy()
        g = d[m].reset_index(drop=True)
        o, widen = _calibrate(res["random"]["blend"][m], g)
        for how, q in (("random", o), ("spatial", _calibrate(res["spatial"]["blend"][m], g, widen)[0])):
            cover.setdefault(how, []).append(q.assign(ok=q.y.between(q.p10, q.p90)))
    for v in range(0, 101, 20):
        s.line(x0 + v * scale, 118, x0 + v * scale, 284)
        s.text(x0 + v * scale, 304, f"{v}%", 12, MUTED, "middle")
    for j, pt in enumerate(TYPES):
        y = 122 + j * 41
        s.text(x0 - 12, y + 21, pt.capitalize(), 13, INK, "end")
        for k, (how, c) in enumerate((("random", BLUE), ("spatial", ORANGE))):
            o = pd.concat(cover[how])
            v = 100 * o.ok[o.property_type == pt].mean()
            s.bar(x0, y + k * 17, v * scale, 15, c)
            s.text(x0 + 84 * scale, y + k * 17 + 12, f"{v:.0f}%", 12)
    s.line(x0 + 80 * scale, 112, x0 + 80 * scale, 284, MUTED, 1.5, 'stroke-dasharray="6 4"')
    s.text(x0 + 80 * scale, 106, "target 80%", 12, MUTED, "middle")
    s.save("range-coverage.svg")


def coverage_map(d):
    s = Svg(920, 462, f"Where the {len(d):,} listings are", "Each dot is a square of about 28 km. Grey: no listing collected, so estimates there are weak.")
    x0, y0, k = 26, 92, 18.4
    X, Y = lambda lon: x0 + (lon - 94.8) * k, lambda lat: y0 + (6.2 - lat) * k
    step = .25
    v = pd.read_parquet(VILLAGES, columns=["inside_lat", "inside_lon"]).dropna()
    cell = lambda a: (np.floor(np.asarray(a) / step) * step + step / 2).round(3)
    land = set(zip(cell(v.inside_lat), cell(v.inside_lon)))
    n = pd.Series(1, index=pd.MultiIndex.from_arrays([cell(d.lat), cell(d.lon)])).groupby(level=[0, 1]).sum()
    for la, lo in sorted(land - set(n.index)):
        s.circle(X(lo), Y(la), 1.9, "#d5dae1")
    levels = [(1, "1 to 9", RAMP[1]), (10, "10 to 99", RAMP[3]), (100, "100 to 999", RAMP[5]), (1000, "1,000 or more", "#0a2a58")]
    for (la, lo), c in n.sort_values().items():
        i = min(3, int(math.log10(c)))
        s.circle(X(lo), Y(la), 2.3 + i * 1.0, levels[i][2])
    x = 32
    s.text(x, 440, "Listings per square:", 12.5, MUTED)
    x += 136
    for i, (_, name, c) in enumerate(levels):
        s.circle(x, 436, 2.3 + i, c)
        s.text(x + 11, 440, name, 12.5, MUTED)
        x += 100
    s.save("coverage-map.svg")


if __name__ == "__main__":
    data, cv = results()
    pipeline(len(data))
    gnn()
    spatial_cv(data)
    model_accuracy(data, cv)
    by_type(data, cv)
    error_curve(data, cv)
    predicted_vs_actual(data, cv)
    calibration(data, cv)
    coverage_map(data)
