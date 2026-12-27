"""Web API: single-point valuation + map page."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .buyrent import report
from .explain import explain
from .model.predict import get_valuer
from .opportunity import for_type

app = FastAPI(title="hargawajar")
WEB = Path(__file__).parent / "web"


class Query(BaseModel):
    lat: float = Field(ge=-11.5, le=6.5)
    lon: float = Field(ge=94.5, le=141.5)
    listing_type: Literal["sale", "rent"]
    property_type: Literal["house", "apartment", "shophouse", "land"]
    land_area: float | None = Field(default=None, gt=0, le=1_000_000)
    building_area: float | None = Field(default=None, gt=0, le=1_000_000)
    bedrooms: float | None = Field(default=None, ge=0, le=50)
    bathrooms: float | None = Field(default=None, ge=0, le=50)
    floors: float | None = Field(default=None, ge=0, le=100)
    certificate: str | None = None
    furnishing: str | None = None
    electricity: float | None = Field(default=None, ge=0, le=1_000_000)
    road_access: Literal["alley_motorbike", "1_car", "2_cars", "main_road"] | None = None
    condition: Literal["new", "renovated", "move_in_ready", "needs_renovation", "land_value_only"] | None = None
    usage: Literal["home", "boarding_rental", "business", "warehouse_industrial"] | None = None
    corner_lot: bool = False
    in_cluster: bool = False
    pool: bool = False
    leasehold: bool = False
    year_built: int | None = Field(default=None, ge=1900, le=2030)
    frontage_m: float | None = Field(default=None, gt=0, le=200)
    farmland: bool = False
    premium: bool = False
    beachfront: bool = False
    subsidised: bool = False
    estate: str | None = Field(default=None, max_length=80)
    asking_price: float | None = Field(default=None, gt=0, le=1e14)   # per year for rent
    years: int = Field(default=5, ge=1, le=10)
    explain: bool = True


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/opportunity")
def opportunity():
    return FileResponse(WEB / "opportunity.html")


@app.get("/api/opportunity/{kind}")
def opportunities(kind: Literal["house", "apartment", "shophouse", "land"]):
    try:
        return for_type(kind)
    except FileNotFoundError:
        raise HTTPException(503, "The opportunity map has not been built. Run `python -m hargawajar.opportunity`.")


class BuyRent(BaseModel):
    price: float = Field(gt=0, le=1e14)
    value: float = Field(gt=0, le=1e14)
    yearly_rent: float = Field(ge=0, le=1e13)
    growth: tuple[float, float, float]
    years: int = Field(default=5, ge=1, le=10)
    down: float = Field(default=0.2, ge=0, le=1)
    loan_rate: float = Field(default=0.11, ge=0, le=0.5)
    loan_years: int = Field(default=20, ge=1, le=30)


@app.post("/api/buy-or-rent")
def buy_or_rent(q: BuyRent):
    if not all(-0.5 < g < 0.5 for g in q.growth):
        raise HTTPException(422, "Growth must be between -50% and 50% a year.")
    return report(**q.model_dump())


@app.get("/api/meta")
def meta():
    try:
        m = get_valuer().meta
    except FileNotFoundError:
        raise HTTPException(503, "The model has not been trained. Run `hargawajar train`.")
    return {"trained_at": m["trained_at"], "segments": m["segments"],
            "certificates": m["categories"]["certificate"],
            "furnishings": m["categories"]["furnishing"]}


@app.post("/api/valuate")
def valuate(q: Query):
    if not (q.land_area or q.building_area):
        raise HTTPException(422, "Enter the land area or the building area.")
    try:
        valuer = get_valuer()
    except FileNotFoundError:
        raise HTTPException(503, "The model has not been trained. Run `hargawajar train`.")
    args = q.model_dump(exclude={"explain"})
    args = {k: (v or None) if isinstance(v, str) else v for k, v in args.items()}
    try:
        result = valuer.assess(**args)
    except ValueError as e:
        raise HTTPException(422, str(e))
    result["input"] = args
    if q.explain:
        result["explanation"] = explain(result)
    return result
