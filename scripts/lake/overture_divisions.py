r"""Overture Maps 'divisions' theme -> data/lake/overture/divisions/<type>/ (Indonesia bbox, GeoParquet zstd).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_divisions.py [--release X|latest] [type ...]
Default types: division division_area
Other types available in this theme: division_boundary
Resumable (finished per-file outputs are skipped). See overture_common.py.
"""
from overture_common import main

if __name__ == "__main__":
    main("divisions", "division division_area".split())
