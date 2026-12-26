"""Compare cross-validated accuracy without vs with Jakarta ZNT (does not overwrite the main model)."""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from hargawajar.config import FEATURES_PARQUET
from hargawajar.model import train as T

data = pd.read_parquet(FEATURES_PARQUET)
base = data[data["source"] != "znt"].copy()
base[["znt_point", "znt_area_med"]] = np.nan
tmp = Path(tempfile.mkdtemp())
base.to_parquet(tmp / "f.parquet", index=False)
T.FEATURES_PARQUET, T.MODEL_DIR = tmp / "f.parquet", tmp
print("== WITHOUT ZNT")
for line in T.train():
    if "/" in line and "MdAPE" in line:
        print(line)
