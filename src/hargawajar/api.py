"""Web API: single-point valuation + map page."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .explain import explain
from .model.predict import get_valuer

app = FastAPI(title="hargawajar")
WEB = Path(__file__).parent / "web"


class Query(BaseModel):
    lat: float = Field(ge=-11.5, le=6.5)
    lon: float = Field(ge=94.5, le=141.5)
    listing_type: Literal["jual", "sewa"]
    property_type: Literal["rumah", "apartemen", "ruko", "tanah"]
    land_area: float | None = Field(default=None, gt=0, le=1_000_000)
    building_area: float | None = Field(default=None, gt=0, le=1_000_000)
    bedrooms: float | None = Field(default=None, ge=0, le=50)
    bathrooms: float | None = Field(default=None, ge=0, le=50)
    floors: float | None = Field(default=None, ge=0, le=100)
    certificate: str | None = None
    furnishing: str | None = None
    electricity: float | None = Field(default=None, ge=0, le=1_000_000)
    road_access: Literal["gang_motor", "1_mobil", "2_mobil", "jalan_raya"] | None = None
    condition: Literal["baru", "renovasi", "siap_huni", "perlu_renovasi", "hitung_tanah"] | None = None
    usage: Literal["hunian", "kos_kontrakan", "usaha", "gudang_industri"] | None = None
    hook: bool = False
    in_cluster: bool = False
    pool: bool = False
    leasehold: bool = False
    year_built: int | None = Field(default=None, ge=1900, le=2030)
    frontage_m: float | None = Field(default=None, gt=0, le=200)
    explain: bool = True


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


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
        result = valuer.valuate(**args)
    except ValueError as e:
        raise HTTPException(422, str(e))
    result["input"] = args
    if q.explain:
        result["explanation"] = explain(result)
    return result
