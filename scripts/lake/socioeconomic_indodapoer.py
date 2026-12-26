"""World Bank INDO-DAPOER (source 45) - full pull via the open World Bank API (no key).

Raw: one gzip JSON per series under raw/ (all regions x all years, incl. nulls).
Tidy: indodapoer_tidy.csv (non-null observations), series.csv, regions.csv. Resumable.
"""
import csv
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import LAKE, get  # noqa: E402

API = "https://api.worldbank.org/v2/sources/45"
OUT = os.path.join(LAKE, "wb_indodapoer")
RAW = os.path.join(OUT, "raw")


def jget(url):
    for attempt in range(5):
        try:
            r = get(url, gap=1.0)
            r.raise_for_status()
            return json.loads(r.content.decode("utf-8-sig"))
        except Exception as e:  # noqa
            print("retry", attempt + 1, url, e)
    raise RuntimeError(url)


def concept(name):
    out, page = [], 1
    while True:
        d = jget(f"{API}/{name}?format=json&per_page=1000&page={page}")
        out += d["source"][0]["concept"][0]["variable"]
        if page >= d["pages"]:
            return out
        page += 1


def main():
    os.makedirs(RAW, exist_ok=True)
    regions = concept("Provinces")
    with open(os.path.join(OUT, "regions.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["region_id", "region_name", "level"])
        for v in regions:
            nm = v["value"]
            lvl = ("province" if nm.endswith("Prop.") else "kabupaten" if nm.endswith("Kab.")
                   else "kota" if nm.endswith("Kota") else "country" if v["id"] == "IDN" else "other")
            w.writerow([v["id"], nm, lvl])
    # series metadata
    series, page = [], 1
    while True:
        d = jget(f"{API}/indicators?format=json&per_page=500&page={page}")
        series += d[1]
        if page >= d[0]["pages"]:
            break
        page += 1
    with open(os.path.join(OUT, "series.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["series_id", "series_name", "unit", "source_organization", "source_note"])
        for s in series:
            w.writerow([s["id"], s["name"], s.get("unit", ""), s.get("sourceOrganization", ""),
                        (s.get("sourceNote") or "").replace("\n", " ")])
    print(len(regions), "regions,", len(series), "series")

    for i, s in enumerate(series):
        dest = os.path.join(RAW, s["id"] + ".json.gz")
        if os.path.exists(dest):
            continue
        rows, page = [], 1
        while True:
            d = jget(f"{API}/Provinces/all/Series/{s['id']}/Time/all?format=json&per_page=30000&page={page}")
            if "source" not in d:
                print("no data", s["id"], str(d)[:200])
                break
            rows += d["source"]["data"]
            if page >= d["pages"]:
                break
            page += 1
        with gzip.open(dest + ".part", "wt", encoding="utf-8") as f:
            json.dump(rows, f)
        os.replace(dest + ".part", dest)
        print(f"{i + 1}/{len(series)} {s['id']} {len(rows)} cells", flush=True)

    # tidy
    n = 0
    tidy = os.path.join(OUT, "indodapoer_tidy.csv")
    with open(tidy + ".part", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["region_id", "region_name", "series_id", "series_name", "year", "value"])
        for s in series:
            p = os.path.join(RAW, s["id"] + ".json.gz")
            if not os.path.exists(p):
                continue
            with gzip.open(p, "rt", encoding="utf-8") as g:
                for row in json.load(g):
                    if row["value"] is None:
                        continue
                    v = {x["concept"]: x for x in row["variable"]}
                    w.writerow([v["Provinces"]["id"], v["Provinces"]["value"], v["Series"]["id"],
                                v["Series"]["value"], v["Time"]["value"], row["value"]])
                    n += 1
    os.replace(tidy + ".part", tidy)
    print("tidy rows:", n)


if __name__ == "__main__":
    main()
