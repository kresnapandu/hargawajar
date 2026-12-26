"""Download WorldPop population rasters for Indonesia (IDN) from data.worldpop.org.

Resumable: a file is skipped when it exists with the server's Content-Length; interrupted
downloads continue from `.part` with an HTTP Range request. Files keep their original names.

Usage:
  python settlement_history_worldpop.py            # everything, priority order
  python settlement_history_worldpop.py --group 1  # one group (see GROUPS)
  python settlement_history_worldpop.py --list
"""
from pathlib import Path
import argparse
import os
import sys
import time

import requests

W = "https://data.worldpop.org/GIS"
UA = {"User-Agent": "hargawajar-research/0.1"}
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history/worldpop")
_last = [0.0]


def polite():
    dt = time.time() - _last[0]
    if dt < 1.0:
        time.sleep(1.0 - dt)
    _last[0] = time.time()


def groups():
    G = []
    r25 = [2020, 2025, 2015, 2030, 2010 + 0] and [2020, 2025, 2015, 2030, 2024, 2023, 2022, 2021, 2019, 2018, 2017, 2016, 2026, 2027, 2028, 2029]
    # 1. yearly 1 km, UN-adjusted, unconstrained (top-down RF model), 2000-2020
    G.append(("1 ppp_1km_unadj_2000_2020", "ppp_1km_UNadj_2000_2020", [
        f"{W}/Population/Global_2000_2020_1km_UNadj/{y}/IDN/idn_ppp_{y}_1km_Aggregated_UNadj.tif" for y in range(2000, 2021)]))
    # 2. 2021/2022 1 km UN-adjusted extension
    G.append(("2 ppp_1km_unadj_2021_2022", "ppp_1km_UNadj_2021_2022",
              [f"{W}/Population/Global_2021_2022_1km_UNadj/unconstrained/{y}/IDN/idn_ppp_{y}_1km_UNadj.tif" for y in (2021, 2022)]
              + [f"{W}/Population/Global_2021_2022_1km_UNadj/constrained/{y}/IDN/idn_ppp_{y}_1km_UNadj_constrained.tif" for y in (2021, 2022)]
              + [f"{W}/Population/Global_2021_2022_1km_UNadj/release_statement.pdf"]))
    # 3. new Global2 release R2025A, 1 km UN-adjusted constrained, yearly 2015-2030
    G.append(("3 R2025A_1km_ua_2015_2030", "R2025A_1km_ua_constrained", [
        f"{W}/Population/Global_2015_2030/R2025A/{y}/IDN/v1/1km_ua/constrained/idn_pop_{y}_CN_1km_R2025A_UA_v1.tif" for y in range(2015, 2031)]))
    # 4. 2020 100 m constrained (BSGM building footprints), raw + UN-adjusted
    G.append(("4 ppp_100m_constrained_2020", "ppp_100m_constrained_2020", [
        f"{W}/Population/Global_2000_2020_Constrained/2020/BSGM/IDN/idn_ppp_2020_UNadj_constrained.tif",
        f"{W}/Population/Global_2000_2020_Constrained/2020/BSGM/IDN/idn_ppp_2020_constrained.tif"]))
    # 5. R2025A 100 m constrained yearly 2015-2030 (most useful years first)
    G.append(("5 R2025A_100m_2015_2030", "R2025A_100m_constrained", [
        f"{W}/Population/Global_2015_2030/R2025A/{y}/IDN/v1/100m/constrained/idn_pop_{y}_CN_100m_R2025A_v1.tif" for y in r25]))
    # 6. age/sex structure 1 km R2025A (zip of 5-year age x sex bands) for 2025 and 2015
    G.append(("6 R2025A_agesex_1km", "R2025A_agesex_1km_ua", [
        f"{W}/AgeSex_structures/Global_2015_2030/R2025A/{y}/IDN/v1/1km_ua/idn_agesex_structures_{y}_CN_1km_R2025A_UA_v1.zip" for y in (2025, 2015)]))
    # 7. 2020 100 m unconstrained, UN-adjusted (882 MB) + metadata
    G.append(("7 ppp_100m_unconstrained_2020", "ppp_100m_unconstrained_2020", [
        f"{W}/Population/Global_2000_2020/2020/IDN/idn_ppp_2020_UNadj.tif",
        f"{W}/Population/Global_2000_2020/2020/IDN/idn_ppp_2020_metadata.html"]))
    # 8. 100 m unconstrained UN-adjusted for 2000 / 2010 / 2015 (long 100 m history; ~0.9 GB each)
    G.append(("8 ppp_100m_unconstrained_2000_2010_2015", "ppp_100m_unconstrained_2000_2020", [
        f"{W}/Population/Global_2000_2020/{y}/IDN/idn_ppp_{y}_UNadj.tif" for y in (2000, 2010, 2015)]))
    return G


def remote_size(url):
    polite()
    r = requests.head(url, headers=UA, timeout=60, allow_redirects=True)
    if r.status_code in (403, 429):
        print(f"BLOCKED {r.status_code} {url} - stopping", flush=True)
        sys.exit(3)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return int(r.headers["Content-Length"])


def fetch(url, dest, total):
    part = dest + ".part"
    for attempt in range(10):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have > total:
            os.remove(part)
            have = 0
        if have < total:
            hdr = dict(UA)
            if have:
                hdr["Range"] = f"bytes={have}-"
            polite()
            try:
                with requests.get(url, headers=hdr, stream=True, timeout=(30, 120)) as r:
                    if r.status_code in (403, 429):
                        print(f"BLOCKED {r.status_code} {url} - stopping", flush=True)
                        sys.exit(3)
                    r.raise_for_status()
                    mode = "ab" if (have and r.status_code == 206) else "wb"
                    with open(part, mode) as f:
                        for chunk in r.iter_content(1 << 18):
                            f.write(chunk)
            except (requests.RequestException, OSError) as ex:
                print(f"  retry {attempt + 1}: {type(ex).__name__} {ex}", flush=True)
                time.sleep(5 * (attempt + 1))
                continue
        if os.path.getsize(part) == total:
            os.replace(part, dest)
            return
    raise RuntimeError(f"failed after retries: {url}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", type=int, action="append")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    for title, sub, urls in groups():
        num = int(title.split()[0])
        if a.group and num not in a.group:
            continue
        d = os.path.join(OUT, sub)
        os.makedirs(d, exist_ok=True)
        print(f"== group {title}: {len(urls)} files", flush=True)
        for url in urls:
            dest = os.path.join(d, url.rsplit("/", 1)[1])
            if a.list:
                print("  ", "have" if os.path.exists(dest) else "MISSING", os.path.basename(dest))
                continue
            total = remote_size(url)
            if total is None:
                print(f"404 {url}", flush=True)
                continue
            if os.path.exists(dest) and os.path.getsize(dest) == total:
                continue
            t0 = time.time()
            fetch(url, dest, total)
            dt = time.time() - t0
            print(f"ok {os.path.basename(dest)} {total / 1e6:.1f} MB in {dt:.0f}s ({total / 1e3 / max(dt, 1):.0f} kB/s)", flush=True)


if __name__ == "__main__":
    main()
