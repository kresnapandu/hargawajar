"""HDX (data.humdata.org) socio-economic datasets for Indonesia: Meta RWI, Meta HRSL population
(GeoTIFF), Social Connectedness, Commuting Zones, Movement Range/Distribution, Cross-Gender Ties,
Kontur population. Resumable. Usage: python socioeconomic_hdx.py [dataset_key ...]

Large GLOBAL csv files are stream-filtered to Indonesia rows (-> *_IDN.csv) and the global file is
deleted; everything else is kept in original format.
"""
import csv
import io
import json
import os
import re
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import LAKE, download, get  # noqa: E402

csv.field_size_limit(1 << 30)
API = "https://data.humdata.org/api/3/action/package_show?id="

# key -> (hdx id, regex on resource name to include, filter spec for global csvs)
# filter spec: {regex on filename: (column names to test, accepted values)}
DATASETS = {
    "meta_rwi": ("relative-wealth-index", r"(?i)indonesia|idn", None),
    "meta_hrsl_population": (
        "indonesia-high-resolution-population-density-maps-demographic-estimates",
        r"(?i)geotiff|metadata", None),
    "meta_social_connectedness": (
        "social-connectedness-index",
        r"(?i)^(country\.csv|gadm1\.csv|geoboundaries_adm1\.csv|gadm2\.zip|geoboundaries_adm2\.zip|all_region_to_country\.zip|.*\.pdf)$",
        {r"^(gadm1|geoboundaries_adm1)\.csv$": (("user_country", "friend_country"), {"ID", "IDN"}),
         r"^country\.csv$": (("user_country", "friend_country", "user_loc", "fr_loc"), {"ID", "IDN"})}),
    "meta_commuting_zones": ("commuting-zones", r".*", {r"\.csv$": (("country",), {"Indonesia"})}),
    "meta_movement_range": ("movement-range-maps", r".*", None),
    "meta_movement_distribution": ("movement-distribution", r".*",
                                   {r"(?i)movement.distribution.*(?<!pdf)$": (("country",), {"IDN"})}),
    "meta_cross_gender_ties": ("cross-gender-ties", r"(?i)country|gadm|geoboundaries|readme", None),
    "kontur_population": ("kontur-population-indonesia", r".*", None),
    "cod_ps_idn": ("cod-ps-idn", r".*", None),      # UNFPA/BPS subnational population statistics
    "ophi_mpi_idn": ("idn-mpi", r".*", None),       # OPHI subnational multidimensional poverty
}


def safe(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")


def filter_csv(src, dst, cols, values):
    n_in = n_out = 0
    with open(src, newline="", encoding="utf-8-sig") as fi, \
            open(dst + ".part", "w", newline="", encoding="utf-8") as fo:
        rd = csv.reader(fi)
        wr = csv.writer(fo)
        header = next(rd)
        idx = [header.index(c) for c in cols if c in header]
        if not idx:
            raise RuntimeError(f"none of {cols} in header {header}")
        wr.writerow(header)
        for row in rd:
            n_in += 1
            if any(row[i] in values for i in idx if i < len(row)):
                wr.writerow(row)
                n_out += 1
    os.replace(dst + ".part", dst)
    print(f"filter {os.path.basename(src)}: {n_in:,} -> {n_out:,} rows")
    return n_out


def movement_range_extract(zpath, outdir):
    """Extract IDN rows from the tab-separated global movement range txt inside the zip."""
    with zipfile.ZipFile(zpath) as z:
        for nm in z.namelist():
            if not nm.lower().endswith(".txt") or "readme" in nm.lower():
                continue
            dst = os.path.join(outdir, safe(os.path.splitext(os.path.basename(nm))[0]) + "_IDN.tsv")
            if os.path.exists(dst):
                continue
            n = 0
            with z.open(nm) as f, open(dst + ".part", "w", encoding="utf-8", newline="") as fo:
                t = io.TextIOWrapper(f, encoding="utf-8")
                header = t.readline()
                fo.write(header)
                ci = header.rstrip("\n").split("\t").index("country")
                for line in t:
                    if line.split("\t")[ci] == "IDN":
                        fo.write(line)
                        n += 1
            os.replace(dst + ".part", dst)
            print(f"extract {nm}: {n:,} IDN rows")


def run(key):
    hdx_id, pat, filt = DATASETS[key]
    outdir = os.path.join(LAKE, key)
    os.makedirs(outdir, exist_ok=True)
    meta = get(API + hdx_id).json()["result"]
    with open(os.path.join(outdir, "hdx_package.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    for r in sorted(meta["resources"], key=lambda r: "general" not in r["name"]):
        name = r["name"]
        if not re.search(pat, name):
            continue
        url = r["url"]
        fname = safe(os.path.basename(url.split("?")[0])) if "humdata.org" in url or "amazonaws" in url else safe(name)
        if not os.path.splitext(fname)[1] and (r.get("format") or "").lower() == "csv":
            fname += ".csv"
        dest = os.path.join(outdir, fname)
        spec = None
        for fp, s in (filt or {}).items():
            if re.search(fp, fname):
                spec = s
        idn = os.path.splitext(dest)[0] + "_IDN.csv"
        if spec and os.path.exists(idn):
            print(f"skip  {os.path.basename(idn)} (filtered)")
            continue
        if "drive.google.com" in url:
            print(f"NOTE {name}: hosted on Google Drive ({url}) - not fetched automatically")
            continue
        size = r.get("size") if "humdata.org" in url else None
        if not download(url, dest, expected_size=None, min_size=max(1, int((size or 1) * 0.9))):
            continue
        if spec:
            filter_csv(dest, idn, *spec)
            os.remove(dest)
        if key == "meta_movement_range" and dest.endswith(".zip"):
            movement_range_extract(dest, outdir)


if __name__ == "__main__":
    for k in (sys.argv[1:] or list(DATASETS)):
        print("==", k)
        run(k)
