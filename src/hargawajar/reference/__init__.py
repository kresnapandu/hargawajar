"""2026 minimum wage: the city/regency wage (UMK) when available, otherwise the provincial one (UMP).

`umr_2026.csv` holds 38 UMP and 253 UMK rows; add more `kabkota` rows and the lookup uses them.
"""
from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

_CSV = Path(__file__).with_name("umr_2026.csv")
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
    prov, kab = {}, {}
    with open(_CSV, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            (prov if r["level"] == "province" else kab)[norm(r["name"])] = float(r["wage_idr"])
    return prov, kab


def umr(province: str | None, city: str | None) -> tuple[float, str]:
    """(monthly minimum wage, 'umk' | 'ump' | 'none')."""
    prov, kab = _tables()
    c = norm(city)
    if c in kab:
        return kab[c], "umk"
    p = norm(province)
    if p in prov:
        return prov[p], "ump"
    if c.startswith("kota jakarta") or c.startswith("kabupaten kepulauan seribu"):
        return prov["dki jakarta"], "ump"
    return float("nan"), "none"
