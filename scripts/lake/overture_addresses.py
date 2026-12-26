r"""Overture Maps 'addresses' theme -> data/lake/overture/addresses/address/ (Indonesia only).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_addresses.py [--release X|latest]
Resumable. See overture_common.py.

Release 2026-11-18.0 has NO Indonesian addresses: the only rows inside the Indonesia
bbox are Singapore (142,210) and Australia (1,187), both labelled
`LicenseRef-Proprietary` in `sources`, so they are filtered out (country = 'ID') and
this script currently writes no data file, only _manifest.json with 0 rows.
"""
from overture_common import main

if __name__ == "__main__":
    main("addresses", ["address"], extra_where="country = 'ID'")
