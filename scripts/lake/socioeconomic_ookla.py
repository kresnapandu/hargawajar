"""Ookla Speedtest open data (fixed + mobile, all quarters 2019Q1..latest) filtered to Indonesia bbox.

Source: public S3 bucket ookla-open-data (anonymous HTTPS). Each global quarterly parquet is
range-read remotely (all columns except the WKT `tile`, only row groups overlapping Indonesia),
filtered by z16 tile centroid (from quadkey) to the Indonesia bbox and written as
data/lake/socioeconomic/ookla_speedtest/type=<t>/year=<y>/quarter=<q>/<name>_IDN.parquet with
tile_x/tile_y = tile centroid lon/lat. Resumable (existing outputs skipped).
"""
import os
import re
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET

import numpy as np
import requests
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import BBOX, LAKE, UA, get  # noqa: E402

BASE = "https://ookla-open-data.s3.amazonaws.com/"
OUT = os.path.join(LAKE, "ookla_speedtest")
PZ = 6  # prefix zoom for coarse filter
CHUNK = 2 << 20
THREADS = 12


def list_keys():
    keys, token = [], None
    while True:
        url = BASE + "?list-type=2&prefix=parquet/performance/"
        if token:
            url += "&continuation-token=" + requests_quote(token)
        root = ET.fromstring(get(url, gap=0.2).content)
        ns = {"s": root.tag.split("}")[0].strip("{")}
        for c in root.findall("s:Contents", ns):
            k = c.find("s:Key", ns).text
            if k.endswith(".parquet"):
                keys.append((k, int(c.find("s:Size", ns).text)))
        nt = root.find("s:NextContinuationToken", ns)
        if nt is None:
            return keys
        token = nt.text


def requests_quote(s):
    from urllib.parse import quote
    return quote(s, safe="")


def tile_to_quadkey(x, y, z):
    q = ""
    for i in range(z, 0, -1):
        d, m = 0, 1 << (i - 1)
        if x & m:
            d += 1
        if y & m:
            d += 2
        q += str(d)
    return q


def lonlat_to_tile(lon, lat, z):
    n = 1 << z
    x = int((lon + 180) / 360 * n)
    y = int((1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def prefixes():
    x0, y1 = lonlat_to_tile(BBOX[0], BBOX[1], PZ)
    x1, y0 = lonlat_to_tile(BBOX[2], BBOX[3], PZ)
    return pa.array([tile_to_quadkey(x, y, PZ) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)])


def quadkey_centroids(qks):
    """Vectorised quadkey (fixed length) -> centroid lon/lat."""
    a = np.array(qks, dtype="S")
    z = a.dtype.itemsize
    d = a.view("S1").reshape(len(a), z).view(np.uint8) - ord("0")
    x = np.zeros(len(a), dtype=np.int64)
    y = np.zeros(len(a), dtype=np.int64)
    for i in range(z):
        x = (x << 1) | (d[:, i] & 1)
        y = (y << 1) | (d[:, i] >> 1)
    n = float(1 << z)
    lon = (x + 0.5) / n * 360 - 180
    lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + 0.5) / n))))
    return lon, lat


def fetch_range(url, lo, hi):
    """GET bytes [lo, hi] with retries (S3 throughput from here is erratic; stalled reads are retried)."""
    for attempt in range(12):
        try:
            r = requests.get(url, headers={"Range": f"bytes={lo}-{hi}", "User-Agent": UA}, timeout=(15, 45))
            if r.status_code in (403, 429):
                raise SystemExit(f"blocked {r.status_code}")
            r.raise_for_status()
            if len(r.content) != hi - lo + 1:
                raise IOError("short range")
            return lo, r.content
        except SystemExit:
            raise
        except Exception as e:  # noqa
            last = e
            time.sleep(1 + attempt)
    raise IOError(f"range {lo}-{hi} failed: {last}")


def sparse_fetch(key, size, tmp):
    """Build a local file holding only the parquet footer + the column chunks we need."""
    url = BASE + key
    tail_n = min(size, 1 << 20)
    _, tail = fetch_range(url, size - tail_n, size - 1)
    flen = struct.unpack("<I", tail[-8:-4])[0] + 8
    if flen > tail_n:
        _, tail = fetch_range(url, size - flen, size - 1)
    with open(tmp, "wb") as f:
        f.truncate(size)
        f.seek(size - len(tail))
        f.write(tail)
    md = pq.ParquetFile(tmp).metadata
    pre_l = sorted(prefixes().to_pylist())
    ranges, rgs = [], []
    for rg in range(md.num_row_groups):
        g = md.row_group(rg)
        st = g.column(0).statistics
        if st is not None and st.has_min_max and not any(st.min[:PZ] <= p <= st.max[:PZ] for p in pre_l):
            continue
        rgs.append(rg)
        for j in range(g.num_columns):
            c = g.column(j)
            if c.path_in_schema == "tile":
                continue
            start = c.data_page_offset
            if c.has_dictionary_page and c.dictionary_page_offset:
                start = min(start, c.dictionary_page_offset)
            ranges.append((start, start + c.total_compressed_size - 1))
    pieces = []
    for lo, hi in ranges:
        while lo <= hi:
            e = min(lo + CHUNK - 1, hi)
            pieces.append((lo, e))
            lo = e + 1
    nbytes = sum(e - l + 1 for l, e in pieces)
    with open(tmp, "r+b") as f, ThreadPoolExecutor(THREADS) as ex:
        for lo, data in ex.map(lambda p: fetch_range(url, *p), pieces):
            f.seek(lo)
            f.write(data)
    return rgs, nbytes


def filter_remote(key, size, dst):
    """Range-read only the needed columns / row groups from S3 (anonymous HTTPS), filter to bbox."""
    tmp = os.path.join(OUT, "_tmp_" + os.path.basename(key))
    rgs, nbytes = sparse_fetch(key, size, tmp)
    pf = pq.ParquetFile(tmp)
    cols = [c for c in pf.schema_arrow.names if c != "tile"]  # WKT square is derivable from quadkey
    pre = prefixes()
    parts, n_in, n_rg = [], pf.metadata.num_rows, len(rgs)
    for rg in rgs:
        t = pf.read_row_group(rg, columns=cols)
        qk = t["quadkey"].cast(pa.string())
        t = t.filter(pc.is_in(pc.utf8_slice_codeunits(qk, 0, PZ), value_set=pre))
        if t.num_rows == 0:
            continue
        qks = t["quadkey"].cast(pa.string()).to_pylist()
        if len(set(map(len, qks))) != 1:
            raise RuntimeError("mixed quadkey lengths")
        lon, lat = quadkey_centroids(qks)
        m = (lon >= BBOX[0]) & (lon <= BBOX[2]) & (lat >= BBOX[1]) & (lat <= BBOX[3])
        t = t.filter(pa.array(m))
        for c in ("tile_x", "tile_y"):
            if c in t.column_names:
                t = t.drop_columns([c])
        t = t.append_column("tile_x", pa.array(lon[m])).append_column("tile_y", pa.array(lat[m]))
        parts.append(t)
    out = pa.concat_tables(parts)
    pq.write_table(out, dst + ".part", compression="zstd")
    os.replace(dst + ".part", dst)
    total_rg = pf.num_row_groups
    del pf
    os.remove(tmp)
    print(f"{os.path.basename(key)}: fetched {nbytes / 1e6:.0f} MB, {n_in:,} global rows, read {n_rg}/{total_rg} row groups"
          f" -> {out.num_rows:,} IDN rows", flush=True)


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None  # optional regex on key
    keys = list_keys()
    print(len(keys), "global files,", sum(s for _, s in keys) / 1e9, "GB")
    for key, size in keys:
        if only and not re.search(only, key):
            continue
        rel = os.path.dirname(key.replace("parquet/performance/", ""))
        name = os.path.basename(key)
        dst = os.path.join(OUT, rel.replace("/", os.sep), name.replace(".parquet", "_IDN.parquet"))
        if os.path.exists(dst):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        for attempt in range(4):
            try:
                filter_remote(key, size, dst)
                break
            except Exception as e:  # noqa
                print(f"retry {attempt + 1} {key}: {e}", flush=True)
                time.sleep(10)


if __name__ == "__main__":
    main()
