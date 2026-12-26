"""Download open GitHub mirrors of Indonesian village boundaries + Kemendagri code tables.

- cahyadsn/wilayah_boundaries (MIT): simplified polygons prov/kab/kec/kel keyed by Kepmendagri
  300.2.2-2430/2025 codes, as MySQL INSERT dumps.
- cahyadsn/wilayah (MIT): kode+nama table (db/wilayah.sql) + archives 2016-2023.
- yonatanyl/KODE-WILAYAH-KEPMENDAGRI-2025: xlsx of the same decree.
- Alf-Anas/batas-administrasi-indonesia (no licence stated): Kemendagri/BIG extracts, 2020 gpkg
  village layer + 2023 update (7z split) for villages and districts.
Resumable: every file is skipped when present.
"""
from admin_public_common import LAKE, fetch_all, get

OUT = LAKE / "boundaries"
RAW = "https://raw.githubusercontent.com"


def tree(repo: str, branch: str) -> list[dict]:
    r = get(f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1")
    r.raise_for_status()
    return [x for x in r.json()["tree"] if x["type"] == "blob"]


def main() -> None:
    items = []
    from urllib.parse import quote
    # 1. cahyadsn/wilayah_boundaries
    for x in tree("cahyadsn/wilayah_boundaries", "main"):
        if x["path"].startswith("db/") or x["path"] in ("README.md", "LICENSE", "change_log.md"):
            items.append((f"{RAW}/cahyadsn/wilayah_boundaries/main/{quote(x['path'])}",
                          OUT / "cahyadsn_wilayah_boundaries" / x["path"]))
    # 2. code tables
    for p in ("db/wilayah.sql", "db/archive/wilayah_2023.sql", "db/archive/wilayah_2022.sql",
              "db/archive/wilayah_2020.sql", "LICENSE", "README.md", "change_log.md"):
        items.append((f"{RAW}/cahyadsn/wilayah/master/{p}", LAKE / "wilayah_codes" / "cahyadsn_wilayah" / p))
    for p in ("KODE-WILAYAH-KEPMENDAGRI-2025.xlsx", "LICENSE", "README.md"):
        items.append((f"{RAW}/yonatanyl/KODE-WILAYAH-KEPMENDAGRI-2025/main/{p}",
                      LAKE / "wilayah_codes" / "yonatanyl_kepmendagri_2025" / p))
    # 3. Alf-Anas
    for x in tree("Alf-Anas/batas-administrasi-indonesia", "master"):
        p = x["path"]
        if p.startswith(("Kel_Desa/", "Kecamatan/", "2020/batas_desa_gpkg/")) or p.endswith("README.md"):
            items.append((f"{RAW}/Alf-Anas/batas-administrasi-indonesia/master/{quote(p)}",
                          OUT / "alfanas_batas_administrasi" / p))
    fetch_all(items, min_size=50)


if __name__ == "__main__":
    main()
