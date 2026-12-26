r"""Overture Maps 'transportation' theme -> data/lake/overture/transportation/<type>/ (Indonesia bbox, GeoParquet zstd).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_transportation.py [--release X|latest] [type ...]
Default types: connector segment
Other types available in this theme: -
Resumable (finished per-file outputs are skipped). See overture_common.py.
"""
from overture_common import main

if __name__ == "__main__":
    main("transportation", "connector segment".split())
