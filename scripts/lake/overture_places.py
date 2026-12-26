r"""Overture Maps 'places' theme -> data/lake/overture/places/place/ (Indonesia bbox, GeoParquet zstd).

Run: C:\dev\hargawajar\.venv\Scripts\python.exe scripts\lake\overture_places.py [--release X|latest]
Resumable (finished per-file outputs are skipped). See overture_common.py.

The contact columns `emails`, `phones`, `socials` are deliberately NOT stored
(RULES.md: no personal contact data; small businesses often list personal ones).
"""
from overture_common import main

if __name__ == "__main__":
    main("places", ["place"], select="* EXCLUDE (emails, phones, socials)")
