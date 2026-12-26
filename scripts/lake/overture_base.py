r"""Overture Maps 'base' theme -> data/lake/overture/base/<type>/ (Indonesia bbox, GeoParquet zstd).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_base.py [--release X|latest] [type ...]
Default types: land_use infrastructure water land
Other types available in this theme: land_cover bathymetry
Resumable (finished per-file outputs are skipped). See overture_common.py.
"""
from overture_common import main

if __name__ == "__main__":
    main("base", "land_use infrastructure water land".split())
