r"""Overture Maps 'buildings' theme -> data/lake/overture/buildings/<type>/ (Indonesia bbox, GeoParquet zstd).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_buildings.py [--release X|latest] [type ...]
Default types: building
Other types available in this theme: building_part
Resumable (finished per-file outputs are skipped). See overture_common.py.
"""
from overture_common import main

if __name__ == "__main__":
    main("buildings", "building".split())
