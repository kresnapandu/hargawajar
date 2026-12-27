"""Merge every seized-asset source into one table: data/lake/gt_transactions/seized_assets.parquet.

One row per advertised lot. Different kinds of price are kept in different columns:
  price_current  reserve price (nilai limit) or the bank's current price
  price_first    highest earlier price known for the same property (bank's struck-through price, or the
                 highest reserve price among repeated auctions); empty when there is none
  price_sold     highest bid seen AFTER the auction closed: the only realised price in this data

`property_key` groups rows that describe the same property (repeated auctions, or one asset published
by both the bank and the state portal). Use one row per key for statistics.

Location: the source's own pin when it lies in the stated city, otherwise the village, district or city
centre matched by name. `geo_precision` says which.

Run: python scripts/lake/gt_transactions_merge_seized.py
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from hargawajar.config import DATA
from hargawajar.geo.osm import haversine_km
from hargawajar.geo.villages import TABLE, norm

ROOT = DATA / "lake" / "gt_transactions"
PIN_MAX_KM = {"village": 6.0, "district": 15.0, "city": 45.0}
STATE_TYPES = {"Rumah": "house", "Ruko": "shophouse", "Tanah": "land", "Apartemen": "apartment"}
MANDIRI_TYPES = {"Rumah Tinggal": "house", "Ruko/Toko": "shophouse", "Tanah Kosong": "land", "Apartemen": "apartment"}
STOP = r"(?=\s+(?:kecamatan|kec|kabupaten|kab|kota|kotamadya|provinsi|propinsi|prov|rt|rw|setempat)\b|[^a-z' ]|$)"
VILLAGE = re.compile(r"\b(?:kelurahan|kel|desa|ds|nagari|gampong)\b\s*[.:/]?\s*([a-z' ]+?)" + STOP, re.I)
DISTRICT = re.compile(r"\b(?:kecamatan|kec|distrik)\b\s*[.:/]?\s*([a-z' ]+?)" + STOP, re.I)
CITY_ALIASES = {"pangkajenekepulauan": "pangkajenedankepulauan", "solo": "surakarta", "tobasamosir": "toba",
                "pahuwato": "pohuwato"}        # names the auction portal uses that differ from the official list
COLS = ["source", "asset_id", "property_type", "category", "sale_method", "price_current", "price_first", "price_sold",
        "auction_closed", "land_area", "building_area", "province", "city", "address", "district", "village",
        "pin_lat", "pin_lon", "date", "n_items"]


def last_bids() -> dict[str, list[tuple[pd.Timestamp, float]]]:
    out: dict[str, list] = {}
    for f in sorted((ROOT / "lelang_go_id/raw/bids").glob("bids_*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        t = pd.Timestamp(d["fetched"], tz="Asia/Jakarta")
        for k, v in d["latestBid"].items():
            out.setdefault(k, []).append((t, float(v or 0)))
    return out


def state() -> pd.DataFrame:
    d = pd.read_csv(ROOT / "lelang_go_id/lots.csv", low_memory=False)
    end = pd.to_datetime(d["auction_end"], utc=True, errors="coerce")
    bids = last_bids()
    closed, sold = [], []
    for lot, e in zip(d["lot_id"], end):
        after = [b for t, b in bids.get(lot, []) if t > e]
        closed.append(bool(after))
        sold.append(max(after) if after and max(after) > 0 else np.nan)
    house = d["title"].str.contains("berikut bangunan", case=False, na=False)
    ptype = d["category"].map(STATE_TYPES)
    ptype[(ptype == "land") & house] = None         # "land including a building" is not vacant land
    return pd.DataFrame({
        "source": "state_auction", "asset_id": d["lot_id"], "property_type": ptype, "category": d["category"],
        "sale_method": "auction", "price_current": d["nilai_limit_idr"], "price_first": np.nan,
        "price_sold": sold, "auction_closed": closed, "land_area": d["land_area_m2_total"], "building_area": np.nan,
        "province": d["province"], "city": d["lokasi"], "address": d["address"], "district": d["district"],
        "village": d["village"], "date": d["auction_end"], "n_items": d["n_items"]})


def mandiri() -> pd.DataFrame:
    d = pd.read_csv(ROOT / "mandiri_lelang/assets.csv", low_memory=False)
    return pd.DataFrame({
        "source": "mandiri", "asset_id": d["uuid"], "property_type": d["category"].map(MANDIRI_TYPES), "category": d["category"],
        "sale_method": np.where(d["selling_methods"].str.contains("LELANG", na=False), "auction", "direct"),
        "price_current": d["price_after_idr"], "price_first": d["price_before_idr"].where(d["price_before_idr"] > d["price_after_idr"]),
        "land_area": d["land_area_m2"], "building_area": d["building_area_m2"], "province": d["province"], "city": d["city"],
        "address": d["address"], "pin_lat": d["latitude"], "pin_lon": d["longitude"], "date": d["updated_at"]})


def cimb() -> pd.DataFrame:
    d = pd.read_csv(ROOT / "cimb_assets/assets.csv")
    pin = d["maps_url"].str.extract(r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)").astype(float)
    at = d["maps_url"].str.extract(r"@(-?\d+\.\d+),(-?\d+\.\d+)").astype(float)
    pin = pin.fillna(at)
    return pd.DataFrame({
        "source": "cimb", "asset_id": d["asset_id"], "property_type": d["property_type"], "category": d["property_type"],
        "sale_method": d["sale_method"].map({"lelang": "auction", "sukarela": "direct", "ayda": "bank_owned"}),
        "price_current": d["price_idr"], "land_area": d["land_area_m2"], "building_area": d["building_area_m2"],
        "province": d["province"], "city": d["city"], "address": d["address"], "district": d["district"],
        "pin_lat": pin[0], "pin_lon": pin[1], "date": d["listed_at"]})


def jatim() -> pd.DataFrame:
    d = pd.read_csv(ROOT / "jatim_assets/assets.csv")
    return pd.DataFrame({
        "source": "jatim", "asset_id": d["asset_id"], "property_type": d["property_type"], "category": d["category"],
        "sale_method": d["sale_method"].map({"Lelang": "auction", "Penjualan Sukarela": "direct"}),
        "price_current": d["price_idr"], "land_area": d["land_area_m2"], "building_area": d["building_area_m2"],
        "province": d["province"], "city": d["city"], "district": d["district"], "date": d["date"]})


def rumah123() -> pd.DataFrame:
    d = pd.read_csv(ROOT / "rumah123_bank_assets/assets.csv")
    flags = d["flags"].fillna("")                    # nearly every ad carries "Lelang", so the other labels win
    method = np.select([flags.str.contains("Jual Sukarela"), flags.str.contains("AYDA")], ["direct", "bank_owned"], "auction")
    return pd.DataFrame({
        "source": "rumah123", "asset_id": d["asset_id"], "property_type": d["property_type"], "category": d["seller"],
        "sale_method": method, "price_current": d["price_idr"],
        "land_area": d["land_area_m2"], "building_area": d["building_area_m2"], "province": d["province"],
        "city": d["city"], "district": d["district"], "pin_lat": d["latitude"], "pin_lon": d["longitude"],
        "date": d["posted_at"]})


def city_key(name) -> str:
    """Name with its kind, because e.g. Kota Bogor and Kabupaten Bogor are different places."""
    s = str(name or "").lower().strip()
    n = norm(name)
    return ("kota:" if s.startswith("kota ") else "kab:" if s.startswith("kab") else "?:") + CITY_ALIASES.get(n, n)


def add_location(df: pd.DataFrame) -> pd.DataFrame:
    t = pd.read_parquet(TABLE, columns=["city", "district", "village", "inside_lat", "inside_lon"])
    t["ck"], t["dk"], t["vk"] = t["city"].map(city_key), t["district"].map(norm), t["village"].map(norm)
    by_city = {}
    for ck, g in t.groupby("ck"):
        entry = {"city": (g.inside_lat.median(), g.inside_lon.median()),
                 "district": {k: (x.inside_lat.median(), x.inside_lon.median()) for k, x in g.groupby("dk")},
                 "village": {k: (x.inside_lat.iloc[0], x.inside_lon.iloc[0]) for k, x in g.groupby(["dk", "vk"])}}
        by_city.setdefault(ck, []).append(entry)
        by_city.setdefault("?:" + ck.split(":")[1], []).append(entry)
    names = {"district": [], "village": []}
    for col, pat in (("district", DISTRICT), ("village", VILLAGE)):
        found = df["address"].fillna("").str.extract(pat)[0]
        # The state portal's columns were cut out of the address less carefully, so the address wins there.
        own = df[col].where(df["source"] != "state_auction")
        names[col] = own.where(own.notna(), found)
    lat, lon, precision, matched = [], [], [], []
    for c, d, v, a, o in zip(df["city"], names["district"], names["village"], df["pin_lat"], df["pin_lon"]):
        level, spot = None, None
        # A name without its kind can match a Kota and a Kabupaten: use the one that knows the district.
        for e in by_city.get(city_key(c), []):
            if (norm(d), norm(v)) in e["village"]:
                level, spot = "village", e["village"][(norm(d), norm(v))]
                break
            if norm(d) in e["district"]:
                level, spot = "district", e["district"][norm(d)]
                break
            level, spot = "city", e["city"]
        ok_pin = pd.notna(a) and pd.notna(o) and -11.5 < a < 6.5 and 94 < o < 142
        if ok_pin and spot and haversine_km(a, o, np.array([spot[0]]), np.array([spot[1]]))[0] <= PIN_MAX_KM[level]:
            lat.append(a), lon.append(o), precision.append("pin")
        elif spot:
            lat.append(spot[0]), lon.append(spot[1]), precision.append(level)
        else:
            lat.append(np.nan), lon.append(np.nan), precision.append(None)
        matched.append(level)
    df["district"], df["village"] = names["district"], names["village"]
    df["lat"], df["lon"], df["geo_precision"], df["name_match"] = lat, lon, precision, matched
    # Many assets on exactly one pin = a default pin (branch office, city centre), not the property.
    pins = df[df["geo_precision"] == "pin"].groupby(["source", "lat", "lon"])["asset_id"].transform("size")
    df.loc[pins.index[pins > 5], "geo_precision"] = "shared_pin"
    return df


def add_property_key(df: pd.DataFrame) -> pd.DataFrame:
    """Union rows with the same city + land area + price in different sources, or the same address + land area."""
    parent = list(range(len(df)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    city = df["city"].map(norm)
    area = df["land_area"].round(0)
    addr = df["address"].fillna("").str.lower().str.replace(r"[^a-z0-9]", "", regex=True)
    ok = area.gt(0)
    keys = [pd.Series(list(zip(city, area, df["price_current"])), index=df.index)[ok & df["price_current"].gt(0)],
            pd.Series(list(zip(city, area, addr)), index=df.index)[ok & (addr.str.len() > 25)]]
    for by_price, k in zip((True, False), keys):
        if by_price:
            # Same price and size can also be twin units of one housing estate. Link two rows only when each
            # source has exactly one candidate.
            n = pd.DataFrame({"k": k, "source": df["source"]}).dropna().groupby(["k", "source"]).size()
            twins = set(n[n > 1].index.get_level_values("k"))
            k = k[~k.isin(twins)]
        first: dict = {}
        for i, v in k.items():
            j = first.setdefault(v, i)
            if j != i:
                parent[root(i)] = root(j)
    df["property_key"] = [root(i) for i in range(len(df))]
    top = df.groupby("property_key")["price_current"].transform("max")
    first_price = df["price_first"].fillna(0).where(df["price_first"].notna(), top.where(top > df["price_current"]))
    df["price_first"] = first_price
    return df


def main() -> None:
    parts = []
    for f in (state, mandiri, cimb, jatim, rumah123):
        d = f().reindex(columns=COLS)
        for c in ("price_current", "price_first", "price_sold", "land_area", "building_area", "pin_lat", "pin_lon", "n_items"):
            d[c] = pd.to_numeric(d[c], errors="coerce")
        d["auction_closed"] = d["auction_closed"].eq(True)
        parts.append(d)
        print(f"{f.__name__}: {len(d)}", flush=True)
    df = add_property_key(add_location(pd.concat(parts, ignore_index=True)))
    df = df.drop(columns=["pin_lat", "pin_lon"]).astype({"asset_id": str})
    df.to_parquet(ROOT / "seized_assets.parquet", index=False)
    print(f"\n{len(df)} rows, {df.property_key.nunique()} distinct properties")
    print(df.groupby("source").agg(rows=("asset_id", "size"), properties=("property_key", "nunique"),
                                   located=("lat", lambda x: round(x.notna().mean(), 3)), first=("price_first", "count"),
                                   closed=("auction_closed", "sum"), sold=("price_sold", "count")).to_string())
    print(pd.crosstab(df["source"], df["geo_precision"].fillna("none")).to_string())
    print(pd.crosstab(df["source"], df["property_type"].fillna("other")).to_string())


if __name__ == "__main__":
    main()
