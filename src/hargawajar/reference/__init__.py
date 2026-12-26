"""2026 minimum wage: the city/regency wage when available, otherwise the provincial one.

`minimum_wage_2026.csv` holds 38 provincial and 253 city/regency rows; add more `city` rows and the lookup uses them.
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

_CSV = Path(__file__).with_name("minimum_wage_2026.csv")
_ALIASES = {
    "daerah khusus ibukota jakarta": "dki jakarta", "jakarta": "dki jakarta",
    "daerah istimewa yogyakarta": "di yogyakarta", "yogyakarta": "di yogyakarta",
    "bangka belitung": "kepulauan bangka belitung",
    "nanggroe aceh darussalam": "aceh",
}


def norm(name: str | None) -> str:
    s = re.sub(r"\(.*?\)", "", (name if isinstance(name, str) else "").lower())
    s = re.sub(r"^kab\.?\s+", "kabupaten ", s.strip())
    s = re.sub(r"\s+", " ", s).strip()
    return _ALIASES.get(s, s)


@lru_cache(maxsize=1)
def _tables() -> tuple[dict, dict]:
    province_wage, city_wage = {}, {}
    with open(_CSV, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            (province_wage if r["level"] == "province" else city_wage)[norm(r["name"])] = float(r["wage_idr"])
    return province_wage, city_wage


def minimum_wage(province: str | None, city: str | None) -> tuple[float, str]:
    """(monthly minimum wage, 'city' | 'province' | 'none')."""
    province_wage, city_wage = _tables()
    c = norm(city)
    if c in city_wage:
        return city_wage[c], "city"
    p = norm(province)
    if p in province_wage:
        return province_wage[p], "province"
    if c.startswith("kota jakarta") or c.startswith("kabupaten kepulauan seribu"):
        return province_wage["dki jakarta"], "province"
    return float("nan"), "none"
