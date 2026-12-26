"""Compare cross-validated accuracy across feature groups (does not overwrite the main model).

A  base                    : listings only, no ZNT, no data-lake features
B  + ZNT                   : adds Jakarta ZNT training rows + ZNT features
C  + data lake             : B + construction growth, settlement history, socioeconomics
D  + description attributes: C + attributes extracted by Claude (road access, condition, corner lot, etc.)
"""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from hargawajar.attributes import X_CATEGORICAL, X_NUMERIC
from hargawajar.config import FEATURES_PARQUET
from hargawajar.geo.growth import FEATURE_NAMES as GROWTH
from hargawajar.geo.history import FEATURE_NAMES as HISTORY
from hargawajar.geo.socio import FEATURE_NAMES as SOCIO
from hargawajar.model import train as T

ZNT = ["znt_point", "znt_area_med"]
LAKE = list(GROWTH) + list(HISTORY) + list(SOCIO)
data = pd.read_parquet(FEATURES_PARQUET)
print("rows:", len(data), "| filled:", {c: round(float(data[c].notna().mean()), 2)
                                         for c in ["built_growth_1km", "settled_share_2015", "rwi", "ntl_2024"]})


def run(name: str, df: pd.DataFrame) -> None:
    tmp = Path(tempfile.mkdtemp())
    df.to_parquet(tmp / "f.parquet", index=False)
    T.FEATURES_PARQUET, T.MODEL_DIR = tmp / "f.parquet", tmp
    print(f"== {name}", flush=True)
    for line in T.train():
        if "MdAPE" in line:
            print(line, flush=True)


def without_attributes(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df[X_NUMERIC] = np.nan
    df[X_CATEGORICAL] = "tidak_disebut"
    return df


a = without_attributes(data[data["source"] != "znt"])
a[ZNT + LAKE] = np.nan
run("A base", a)
b = without_attributes(data)
b[LAKE] = np.nan
run("B + ZNT", b)
run("C + ZNT + data lake", without_attributes(data))
run("D + description attributes (Claude)", data)
