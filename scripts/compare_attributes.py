"""Quick run: add description attributes to the existing feature table, then compare accuracy without/with them."""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from hargawajar.attributes import X_CATEGORICAL, X_FEATURES, X_NUMERIC, defaults_for_rows, merge_extracted
from hargawajar.config import FEATURES_PARQUET
from hargawajar.model import train as T
from hargawajar.rules import load

data = pd.read_parquet(FEATURES_PARQUET).drop(columns=[c for c in X_FEATURES], errors="ignore")
with_x, _ = merge_extracted(data[["url", "posted_at"]].assign(
    land_area=np.nan, building_area=np.nan, bedrooms=np.nan, floors=np.nan,
    certificate=None, furnishing=None), load())
data = defaults_for_rows(pd.concat([data, with_x[X_FEATURES]], axis=1))
data.to_parquet(FEATURES_PARQUET, index=False)
print("attributes added to", FEATURES_PARQUET, flush=True)


def run(name, df):
    tmp = Path(tempfile.mkdtemp())
    df.to_parquet(tmp / "f.parquet", index=False)
    T.FEATURES_PARQUET, T.MODEL_DIR = tmp / "f.parquet", tmp
    print(f"== {name}", flush=True)
    for line in T.train():
        if "MdAPE" in line:
            print(line, flush=True)


base = data.copy()
base[X_NUMERIC] = np.nan
base[X_CATEGORICAL] = "tidak_disebut"
run("WITHOUT description attributes", base)
run("WITH description attributes", data)
