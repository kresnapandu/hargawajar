"""Residual analysis: which part of the price does the model not explain yet?

Retrains the median model with 5-fold cross-validation (same features as the main model), then
measures the mean log-price residual (actual - predicted) per description keyword and per attribute.
Positive residual = model too low; negative = too high.
"""
import re
import sqlite3

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from hargawajar.config import DB_PATH, FEATURES_PARQUET
from hargawajar.model.common import CATEGORICAL, NB_FEATURES, design, neighbor_features, source_kind
from hargawajar.model.train import PARAMS

data = pd.read_parquet(FEATURES_PARQUET)
data = data[data["source"] != "znt"].reset_index(drop=True)
data["source_kind"] = source_kind(data)
cats = {c: sorted(data[c].dropna().unique().tolist()) for c in CATEGORICAL}
with sqlite3.connect(DB_PATH) as con:
    desc = pd.read_sql_query("SELECT url, description, title FROM listings", con)
data = data.drop(columns=[c for c in ("description", "title") if c in data]).merge(desc, on="url", how="left")

res = []
for lt, df in data.groupby("listing_type"):
    df = df.reset_index(drop=True)
    y = np.log(df["price"])
    pred = pd.Series(np.nan, index=df.index)
    for tr, te in KFold(5, shuffle=True, random_state=1).split(df):
        a, b = df.iloc[tr].copy(), df.iloc[te].copy()
        a[NB_FEATURES] = neighbor_features(a, a, leave_one_out=True)
        b[NB_FEATURES] = neighbor_features(a, b, leave_one_out=False)
        m = lgb.LGBMRegressor(objective="quantile", alpha=0.5, **PARAMS).fit(design(a, cats), y.iloc[tr])
        pred.iloc[te] = m.predict(design(b, cats))
    df["resid"] = y - pred
    res.append(df)
r = pd.concat(res, ignore_index=True)
print(f"listings: {len(r)} | residual |median| {r.resid.abs().median():.3f} log (~{np.expm1(r.resid.abs().median()):.0%})\n")

text = (r["title"].fillna("") + " " + r["description"].fillna("")).str.lower()
KEYS = {
    "corner lot": r"\bhook\b|\bpojok\b|\bsudut\b",
    "on a main road": r"pinggir jalan|tepi jalan|jalan raya|jl\.? raya|main road",
    "access for 2+ cars": r"2 mobil|dua mobil|papasan|jalan lebar|row jalan",
    "alley / motorbike only": r"\bgang\b|\bgg\b|1 motor|motor saja",
    "gated cluster": r"cluster|one gate|onegate|security 24|keamanan 24",
    "swimming pool": r"kolam renang|swimming pool|private pool",
    "brand new": r"\bbaru\b|brand new|\bgres+\b|baru jadi",
    "renovated / move-in ready": r"renovasi|siap huni|move in",
    "land value only / old": r"hitung tanah|bangunan tua|rumah tua|harga tanah",
    "needs cash / quick sale": r"butuh uang|jual cepat|dijual cepat|bu\b|turun harga|nego sampai",
    "flood free": r"bebas banjir|tidak banjir|anti banjir",
    "near toll road": r"dekat tol|akses tol|pintu tol|gerbang tol",
    "near station/krl/mrt": r"stasiun|krl|\bmrt\b|\blrt\b",
    "near mall": r"dekat mall|dekat mal\b|ke mall",
    "furnished": r"full furnish|fully furnish|furnished",
    "view / high floor": r"\bview\b|lantai tinggi|high floor",
    "shm certificate mentioned": r"\bshm\b",
    "imb/pbg mentioned": r"\bimb\b|\bpbg\b",
    "boarding house / rental units": r"\bkos\b|\bkost\b|kontrakan|rumah kos",
    "warehouse / commercial": r"gudang|komersial|usaha|kantor",
    "frontage width (m)": r"lebar (muka|depan)|\blm\b|frontage",
}
rows = []
for name, pat in KEYS.items():
    hit = text.str.contains(pat, regex=True)
    for lt in ("jual", "sewa"):
        m = hit & (r.listing_type == lt)
        if m.sum() >= 30:
            rows.append((name, lt, int(m.sum()), r.loc[m, "resid"].mean(), r.loc[~m & (r.listing_type == lt), "resid"].mean()))
kw = pd.DataFrame(rows, columns=["keyword", "listing_type", "n", "resid_with", "resid_without"])
kw["difference_%"] = (np.expm1(kw["resid_with"] - kw["resid_without"]) * 100).round(1)
kw["t"] = 0.0
for i, row in kw.iterrows():
    hit = text.str.contains(KEYS[row["keyword"]], regex=True) & (r.listing_type == row["listing_type"])
    a, b = r.loc[hit, "resid"], r.loc[~hit & (r.listing_type == row["listing_type"]), "resid"]
    kw.at[i, "t"] = round((a.mean() - b.mean()) / np.sqrt(a.var() / len(a) + b.var() / len(b)), 1)
print("DESCRIPTION KEYWORDS (price difference the model does not explain)")
print(kw.sort_values("t", key=abs, ascending=False).to_string(index=False), "\n")

print("ATTRIBUTES")
r["has_description"] = r["description"].fillna("").str.len() > 80
r["desc_length"] = pd.qcut(r["description"].fillna("").str.len(), 4, labels=["q1 short", "q2", "q3", "q4 long"], duplicates="drop")
r["listing_year"] = pd.cut(r["posted_year"], [0, 2021, 2023, 2025, 2030], labels=["<=2021", "2022-23", "2024-25", "2026"])
r["precision"] = r["geo_precision"]
r["building_ratio"] = pd.cut(r["building_area"] / r["land_area"], [0, 0.6, 1.0, 1.6, 100], labels=["<0.6", "0.6-1", "1-1.6", ">1.6"])
for col in ("precision", "listing_year", "desc_length", "certificate", "furnishing", "building_ratio"):
    g = r.groupby(["listing_type", col], observed=True)["resid"].agg(["count", "mean", lambda s: s.abs().median()])
    g.columns = ["n", "mean_resid", "median_error"]
    g["mean_resid"] = (np.expm1(g["mean_resid"]) * 100).round(1)
    g["median_error"] = (np.expm1(g["median_error"]) * 100).round(1)
    print(g[g.n >= 30].to_string(), "\n")

print("MEDIAN ERROR PER PROVINCE (>=80 listings)")
g = r.groupby("province")["resid"].agg(["count", lambda s: np.expm1(s.abs().median()) * 100])
g.columns = ["n", "median_error_%"]
print(g[g.n >= 80].sort_values("median_error_%").round(1).to_string())
r[["url", "listing_type", "property_type", "province", "resid"]].to_parquet("data/residuals.parquet", index=False)
