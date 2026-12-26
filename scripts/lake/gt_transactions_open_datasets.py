"""Open academic / government datasets with Indonesian property price / land-value data.

Resumable: each entry is (url, dest relative to OUT, expected_size or None).
  - downloads to <dest>.part (HTTP Range resume where the server supports it) then renames
  - skips files that already exist with the expected size (or any non-zero size if unknown)
  - stops on a host after 401/403/429 (no retries, no evasion)

Run:  C:\\dev\\hargawajar\\.venv\\Scripts\\python.exe C:\\dev\\hargawajar\\scripts\\lake\\gt_transactions_open_datasets.py
      (optional args: dataset directory names to restrict to, e.g. `jakarta_njop_regulations`)

Rules: see scripts/lake/RULES.md (UA hargawajar-research/0.1, >= 1 s between requests per host,
no logins). Downloaded files are data only; never execute anything from the data directories.
"""
import os
import sys
import time
import urllib.parse

import requests

UA = "hargawajar-research/0.1"
OUT = r"C:\dev\hargawajar\data\lake\gt_transactions\open_datasets"
GAP = 1.2  # seconds between requests to the same host

MENDELEY = "https://data.mendeley.com/public-files/datasets"
HF = "https://huggingface.co/datasets"
JDIH = "https://jdih.jakarta.go.id/dokumenPeraturanDirectory/0031"
SBY = "https://ckan.surabaya.go.id"

ENTRIES = [
    # --- Surabaya land acquisition compensation, Pemkot Surabaya open data (CKAN datastore)
    (SBY + "/api/3/action/datastore_search?resource_id=a202f294-a081-4256-afbe-c2a0461d2a34&limit=32000",  # 4 records on 2026-12-10
     r"surabaya_land_acquisition\luas_pengadaan_tanah_non_infrastruktur_2022.datastore.json", None),
    (SBY + "/api/3/action/datastore_search?resource_id=d9399d59-cc42-403c-b3e8-664aabccca88&limit=32000",
     r"surabaya_land_acquisition\lokasi_lahan_dibebaskan_kepentingan_umum_2022.datastore.json", None),
    (SBY + "/api/3/action/package_show?id=2400-5499-236",
     r"surabaya_land_acquisition\package_2400-5499-236.json", None),
    (SBY + "/api/3/action/package_show?id=2400-5497-236",
     r"surabaya_land_acquisition\package_2400-5497-236.json", None),

    # --- Jakarta NJOP regulations (Pergub/Kepgub) with sample NJOP-per-street annex pages + DBKB
    (JDIH + "/2014PERGUB0031265.pdf", r"jakarta_njop_regulations\2014PERGUB0031265_NJOP_2015.pdf", 4714327),
    (JDIH + "/2018PERGUB003124.pdf", r"jakarta_njop_regulations\2018PERGUB003124_NJOP_2018.pdf", 544027),
    (JDIH + "/2019PERGUB003137.pdf", r"jakarta_njop_regulations\2019PERGUB003137_NJOP_2019.pdf", 880559),
    (JDIH + "/2020PERGUB003134.pdf", r"jakarta_njop_regulations\2020PERGUB003134_NJOP_2020.pdf", 1018102),
    (JDIH + "/2022KEPGUB0031336.pdf", r"jakarta_njop_regulations\2022KEPGUB0031336_NJOP_2022.pdf", 346048),

    # --- LOWER VALUE (asking / list prices) ---------------------------------------------------
    # Surabaya marketplace listings Oct 2018 - Oct 2019, W. Wibowo (ITS), Mendeley Data, CC BY 4.0
    (MENDELEY + "/k6h4fp832b/files/8012f793-df7d-45ed-b46f-ffc972a6ba7e/file_downloaded",
     r"surabaya_listings_2018_2019_mendeley\property price data.xlsx", 998733),
    # Indonesia affordable / subsidised housing projects (list prices, lat/lon), HF, CC0 1.0
    (HF + "/web3hungry/indonesia-affordable-housing/resolve/main/indonesia_housing_dataset.csv",
     r"indonesia_affordable_housing_hf\indonesia_housing_dataset.csv", 25533951),
    (HF + "/web3hungry/indonesia-affordable-housing/resolve/main/README.md",
     r"indonesia_affordable_housing_hf\README.upstream.md", 4926),
    (HF + "/web3hungry/indonesia-affordable-housing/resolve/main/USAGE.md",
     r"indonesia_affordable_housing_hf\USAGE.upstream.md", 7255),
]

session = requests.Session()
session.headers["User-Agent"] = UA
_last = {}
_blocked = set()


def polite(host):
    wait = GAP - (time.time() - _last.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last[host] = time.time()


def download(url, dest, expected):
    host = urllib.parse.urlsplit(url).netloc
    name = os.path.relpath(dest, OUT)
    if os.path.exists(dest):
        sz = os.path.getsize(dest)
        if (expected is None and sz > 0) or sz == expected:
            print(f"skip    {name} ({sz:,} B)")
            return True
        print(f"resize  {name}: on disk {sz:,} != expected {expected:,}; refetching")
        os.remove(dest)
    if host in _blocked:
        print(f"BLOCKED {name}: host {host} refused earlier, not retrying")
        return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    for attempt in range(4):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        polite(host)
        try:
            with session.get(url, headers=headers, stream=True, timeout=(30, 300)) as r:
                if r.status_code in (401, 403, 429):
                    _blocked.add(host)
                    print(f"BLOCKED {name}: HTTP {r.status_code} from {host} - stopping on this host")
                    return False
                if r.status_code == 416 and have:
                    pass  # .part already complete
                else:
                    r.raise_for_status()
                    mode = "ab" if (have and r.status_code == 206) else "wb"
                    with open(part, mode) as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
        except requests.RequestException as e:
            print(f"retry   {name}: {e} (attempt {attempt + 1}/4)")
            time.sleep(5 * (attempt + 1))
            continue
        sz = os.path.getsize(part)
        if expected is not None and sz != expected:
            print(f"retry   {name}: got {sz:,} B, expected {expected:,} (attempt {attempt + 1}/4)")
            if sz > expected:
                os.remove(part)
            time.sleep(5)
            continue
        if sz == 0:
            os.remove(part)
            print(f"retry   {name}: empty response")
            continue
        os.replace(part, dest)
        print(f"ok      {name} ({sz:,} B)")
        return True
    print(f"FAILED  {name}")
    return False


def main():
    only = set(sys.argv[1:])
    ok = bad = 0
    for url, rel, expected in ENTRIES:
        if only and rel.split("\\")[0] not in only:
            continue
        if download(url, os.path.join(OUT, rel), expected):
            ok += 1
        else:
            bad += 1
    print(f"done: {ok} ok, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
