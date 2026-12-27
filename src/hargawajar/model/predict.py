"""Value one property: fair price range, price drivers and comparables."""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache

import lightgbm as lgb
import numpy as np
import pandas as pd

from ..config import MODEL_DIR
from ..adtext import match_place
from ..attributes import for_prediction
from ..benchmarks import benchmarks
from ..buyrent import report as buy_or_rent
from ..geo.projects import near as projects_near
from ..geo.osm import haversine_km
from ..outlook import outlook
from ..pricecheck import check_price
from ..geo.risk import FEATURE_NAMES as RISK_NAMES, risk_deduction, risk_report
from ..pipeline import context_features, location_features
from .common import FEATURES, NB_FEATURES, QUANTILES, design, neighbor_features

FAR_KM = 25.0  # farther than this from every listing = outside the data's reach

LABELS = {
    "land_area": "land area", "building_area": "building area", "bedrooms": "bedrooms",
    "bathrooms": "bathrooms", "floors": "number of floors", "electricity": "electricity capacity",
    "lat": "position (latitude)", "lon": "position (longitude)", "posted_year": "price year",
    "pop_density": "population density", "pop_density_area": "population density nearby",
    "min_wage": "regional minimum wage", "dist_city_center_km": "distance to city centre",
    "nb_logppm2": "price/m² of nearby listings", "nb_dist_km": "distance to comparable listings",
    "nb_n5km": "similar listings within 5 km",
    "dist_school_km": "distance to school", "dist_university_km": "distance to university",
    "dist_hospital_km": "distance to hospital/clinic", "dist_market_km": "distance to market",
    "dist_bank_km": "distance to bank", "dist_mall_km": "distance to mall",
    "dist_supermarket_km": "distance to supermarket", "dist_station_km": "distance to station",
    "dist_toll_km": "distance to toll gate", "dist_major_road_km": "distance to main road",
    "dist_arterial_km": "distance to arterial road", "near_road_rank": "nearest road class",
    "near_road_dist_km": "distance to nearest road", "road_points_500m": "road density within 500 m",
    "major_road_points_1km": "main road density within 1 km",
    "n_food_1km": "places to eat within 1 km", "n_food_3km": "places to eat within 3 km",
    "n_retail_1km": "shops within 1 km", "n_retail_3km": "shops within 3 km",
    "n_school_1km": "schools within 1 km", "n_school_3km": "schools within 3 km",
    "n_bank_1km": "banks within 1 km", "n_bank_3km": "banks within 3 km",
    "n_office_1km": "offices within 1 km", "n_office_3km": "offices within 3 km",
    "poi_total_1km": "all amenities within 1 km", "znt_point": "official land value (ZNT) here",
    "znt_area_med": "official land value (ZNT) nearby", "source_kind": "price source type",
    "x_road_access": "road access", "x_road_width_m": "road width", "x_condition": "building condition",
    "x_usage": "usage", "x_building_age": "building age", "x_corner_lot": "corner lot",
    "x_frontage_m": "frontage", "x_distressed": "distressed seller", "x_in_cluster": "in a gated cluster",
    "x_pool": "private pool", "x_leasehold": "leasehold", "x_farmland": "farmland", "x_premium": "premium finish",
    "x_beachfront": "beachfront", "x_subsidised": "subsidised housing",
    "name_logppm2": "price/m² in the same estate or building", "name_n": "ads in the same estate or building",
    "rwi": "relative wealth index", "ntl_2024": "night lights (economic activity)",
    "ntl_growth_2014_2024": "night light growth 2014-2024",
    "settled_share_1985": "share built up by 1985", "settled_share_2000": "share built up by 2000",
    "settled_share_2015": "share built up by 2015", "settled_after_2000": "share built up after 2000",
    "settled_median_year": "median year the area was built up",
    "pop_cagr_2000_2020": "population growth 2000-2020", "pop_cagr_2010_2020": "population growth 2010-2020",
    "built_frac_1km": "building density within 1 km", "built_growth_1km": "building growth within 1 km (2016-2023)",
    "built_slope_1km": "built-up area trend within 1 km", "built_accel_1km": "building growth acceleration within 1 km",
    "bldg_count_1km": "buildings within 1 km", "count_growth_1km": "growth in building count within 1 km",
    "volume_growth_1km": "growth in building volume within 1 km", "height_idx_1km": "building height index within 1 km",
    "built_frac_3km": "building density within 3 km", "built_growth_3km": "building growth within 3 km (2016-2023)",
    "property_type": "property type", "certificate": "certificate", "furnishing": "furnishing",
    "province": "province",
}
ROAD_CLASS = {1: "toll road", 2: "primary arterial", 3: "arterial", 4: "collector", 5: "main local",
              6: "local", 7: "residential", 8: "alley/access", 9: "none within 500 m"}



@lru_cache(maxsize=256)
def _location(lat: float, lon: float) -> dict:
    return location_features(lat, lon)


class Valuer:
    def __init__(self):
        self.meta = json.loads((MODEL_DIR / "meta.json").read_text(encoding="utf-8"))
        self.models, self.ref = {}, {}
        for lt in self.meta["segments"]:
            self.models[lt] = {q: lgb.Booster(model_file=str(MODEL_DIR / f"{lt}_q{int(q * 100)}.txt"))
                               for q in QUANTILES}
            self.ref[lt] = pd.read_parquet(MODEL_DIR / f"{lt}_ref.parquet")
        self.gnn_weight = self.meta.get("gnn_weight", 0.0)
        if self.gnn_weight:
            from .gnn import GNN  # load torch only when needed
            self.gnn = GNN.load(MODEL_DIR / "gnn.pt")
        self.all_ref = pd.concat(self.ref.values(), ignore_index=True)

    def predict_rows(self, rows: pd.DataFrame, listing_type: str, X: pd.DataFrame | None = None) -> np.ndarray:
        """Low, middle and high price of each row (all features and `area` filled in)."""
        X = design(rows, self.meta["categories"])[FEATURES] if X is None else X
        logs = np.column_stack([self.models[listing_type][q].predict(X) for q in QUANTILES])
        if self.gnn_weight:
            g = self.gnn.predict_log_price(rows.assign(listing_type=listing_type).reset_index(drop=True))
            logs = (1 - self.gnn_weight) * logs + self.gnn_weight * g
        logs = np.sort(logs, axis=1)
        widen = self.meta["conformal"].get(listing_type, 0.0)
        return np.exp(logs + np.array([-widen, 0.0, widen]))

    def _region(self, lat: float, lon: float) -> tuple[dict, float]:
        """Province/city come from the nearest listing (no external geocoding service)."""
        d = haversine_km(lat, lon, self.all_ref["lat"].to_numpy(), self.all_ref["lon"].to_numpy())
        i = int(np.argmin(d))
        return self.all_ref.iloc[i].to_dict(), float(d[i])

    def _comps(self, ref: pd.DataFrame, lat, lon, ptype, area, mid, n=8) -> list[dict]:
        """The most similar ads. `adjusted` = what the ad would ask if it had this size, location and year."""
        r = ref[ref["property_type"] == ptype].copy()
        if r.empty:
            return []
        r["dist_km"] = haversine_km(lat, lon, r["lat"].to_numpy(), r["lon"].to_numpy())
        r = r.nsmallest(40, "dist_km")
        if area:
            # Similar in size and close by: log-area difference + a 0.1 penalty per km.
            r["score"] = (np.log(r["area"]) - np.log(area)).abs() + r["dist_km"] / 10
            r = r.sort_values("score")
        cols = ["property_type", "price", "ppm2", "area", "land_area", "building_area", "bedrooms",
                "district", "subdistrict", "city", "dist_km", "posted_year", "url", "certificate", "x_condition", "x_road_access",
                "geo_precision", "adjusted"]
        r["adjusted"] = r["price"] / np.exp(r["cv_log"]) * mid if "cv_log" in r else np.nan
        out = r.head(n).reindex(columns=cols).astype(object).replace({np.nan: None}).to_dict("records")
        return out

    def valuate(self, *, lat: float, lon: float, listing_type: str, property_type: str,
                land_area: float | None = None, building_area: float | None = None,
                bedrooms: float | None = None, bathrooms: float | None = None,
                floors: float | None = None, certificate: str | None = None,
                furnishing: str | None = None, electricity: float | None = None,
                road_access: str | None = None, condition: str | None = None,
                usage: str | None = None, corner_lot: bool = False, in_cluster: bool = False,
                pool: bool = False, leasehold: bool = False, year_built: int | None = None,
                frontage_m: float | None = None, farmland: bool = False, premium: bool = False,
                beachfront: bool = False, subsidised: bool = False, estate: str | None = None) -> dict:
        if listing_type not in self.models:
            raise ValueError(f"model '{listing_type}' has not been trained")
        region, region_km = self._region(lat, lon)
        loc = _location(lat, lon)
        ctx = context_features(lat, lon, region["province"], region["city"],
                               region["city_lat"], region["city_lon"])
        ref = self.ref[listing_type]
        place = None
        if estate and "place_key" in ref:
            # The estate may lie across a city border from the nearest ad, so look at every ad within 10 km.
            near = ref[ref["place_key"].notna() & (haversine_km(lat, lon, ref["lat"].to_numpy(), ref["lon"].to_numpy()) <= 10)]
            place = match_place(estate, set(near["place_key"]))
            if place:
                region = {**region, "city": near.loc[near["place_key"] == place, "city"].mode()[0]}
        row = pd.DataFrame([{
            "city": region["city"], "place_key": place, "lat": lat, "lon": lon, "property_type": property_type, "land_area": land_area,
            "building_area": building_area, "bedrooms": bedrooms, "bathrooms": bathrooms,
            "floors": floors, "certificate": certificate, "furnishing": furnishing,
            "electricity": electricity, "province": region["province"],
            "posted_year": datetime.now().year, **loc, **ctx,
            **for_prediction(road_access, condition, usage, corner_lot, in_cluster, pool, leasehold,
                             year_built, frontage_m, farmland=farmland, premium=premium,
                             beachfront=beachfront, subsidised=subsidised),
        }])
        row[NB_FEATURES] = neighbor_features(ref, row, leave_one_out=False)
        X = design(row, self.meta["categories"])[FEATURES]

        models = self.models[listing_type]
        by_building = property_type in ("apartment", "shophouse")
        area = (building_area or land_area) if by_building else (land_area or building_area)
        if not area:
            raise ValueError("enter the land area or the building area")
        low, mid, high = self.predict_rows(row.assign(area=float(area)), listing_type, X)[0]

        contrib = models[0.5].predict(X, pred_contrib=True)[0][:-1]
        order = np.argsort(-np.abs(contrib))[:8]
        drivers = [{
            "feature": FEATURES[i], "label": LABELS.get(FEATURES[i], FEATURES[i]),
            "value": None if pd.isna(X.iloc[0, i]) else (X.iloc[0, i] if isinstance(X.iloc[0, i], str) else float(X.iloc[0, i])),
            "effect_pct": round(float(np.expm1(contrib[i])) * 100, 1),
        } for i in order]

        report = risk_report(loc)
        cut = risk_deduction(report)
        after = {"low": low * (1 - cut["high"]), "mid": mid * (1 - cut["share"]), "high": high * (1 - cut["low"])}

        seg = self.meta["segments"][listing_type].get(property_type) or self.meta["segments"][listing_type]["all"]
        n5 = float(row["nb_n5km"].iloc[0]) if pd.notna(row["nb_n5km"].iloc[0]) else 0.0
        if region_km > FAR_KM or n5 < 3:
            confidence = "low"
        elif n5 >= 10 and seg["mdape"] <= 0.25:
            confidence = "good"
        else:
            confidence = "medium"
        return {
            "listing_type": listing_type, "property_type": property_type,
            "unit": "Rp" if listing_type == "sale" else "Rp/year",
            "low": float(low), "mid": float(mid), "high": float(high),
            "after_risk": {k: float(x) for k, x in after.items()},   # low/high also carry the uncertainty of the deduction
            "risk_deduction": cut, "risks": report,
            "benchmarks": benchmarks(listing_type, property_type, float(mid)),
            "per_m2": float(mid / area),
            "area_basis": "building" if by_building else "land",
            "confidence": confidence,
            "nearest_listing_km": round(region_km, 2),
            "region": {k: region.get(k) for k in ("province", "city", "district")},
            "segment_accuracy": seg,
            "drivers": drivers,  # from the LightGBM half
            "location": {**{k: (None if pd.isna(v) else round(float(v), 3)) for k, v in {**loc, **ctx}.items() if k not in RISK_NAMES},
                         "near_road_class": ROAD_CLASS.get(int(loc["near_road_rank"]))},
            "neighbors": {"median_ppm2": None if pd.isna(row["nb_logppm2"].iloc[0]) else float(np.exp(row["nb_logppm2"].iloc[0])),
                          "count_5km": n5},
            "estate": {"name": place, "ads": int(row["name_n"].iloc[0]),
                       "median_ppm2": None if pd.isna(row["name_logppm2"].iloc[0]) else float(np.exp(row["name_logppm2"].iloc[0]))} if place else None,
            "projects": projects_near(lat, lon),
            "comps": self._comps(ref, lat, lon, property_type, area, float(mid)),
            "basis": "asking prices (listings), not transaction prices",
        }

    def assess(self, asking_price: float | None = None, years: int = 5, **given) -> dict:
        """The two main answers: is the asking price too high, and how may the value change?"""
        result = self.valuate(**given)
        result["price_check"] = check_price(asking_price, result, given) if asking_price else None
        result["outlook"] = None
        if given["listing_type"] == "sale":
            rent = None
            if given["property_type"] != "land" and "rent" in self.models:     # land rents are too uncertain (57% error)
                rent = self.valuate(**{**given, "listing_type": "rent"})["mid"]
            result["outlook"] = outlook(given["property_type"], given["lat"], given["lon"], _location(given["lat"], given["lon"]),
                                        result["region"], result["mid"], years, asking_price, rent)
            o = result["outlook"]
            if o and rent and not given.get("leasehold"):
                result["buy_or_rent"] = buy_or_rent(o["paid"], rent, (o["rate_low"], o["rate"], o["rate_high"]), years, o["start"])
        return result


@lru_cache(maxsize=1)
def get_valuer() -> Valuer:
    return Valuer()
