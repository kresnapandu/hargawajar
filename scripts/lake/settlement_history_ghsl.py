"""Download GHSL (EU JRC Global Human Settlement Layer) R2023A tiles covering Indonesia.

Resumable: every finished tile is recorded in <out>/_manifest.json and its extracted .tif is
checked on disk; interrupted downloads continue from the `.part` file with an HTTP Range request.

Grid used: WGS84 (EPSG:4326) 3 arc-second (~92 m at the equator) for BUILT_S / BUILT_V / POP /
BUILT_H, WGS84 30 arc-second for SMOD, Mollweide (ESRI:54009) 10 m for BUILT_C (only grid shipped).
WGS84 tiles are 10x10 degrees: column C1 starts at lon -180.0, row R1 at lat +89.1 (approx);
Indonesia (lon 94.5..141.5, lat -11.5..6.5) = R9..R11 x C28..C33 (R11_C29 does not exist: ocean).

The JRC host is very slow from Indonesia (10-100 kB/s, frequent stalls) and every tile zip carries a
1.4 MB copy of the data-package PDF, so the script does NOT download whole zips: it reads the zip
central directory with an HTTP Range request and then range-downloads only the GeoTIFF member
(deflate stream), inflates it locally and checks the CRC32. Stalls are retried forever with backoff.

Usage:
  python settlement_history_ghsl.py                 # full plan, priority order
  python settlement_history_ghsl.py --phase 1       # one phase only
  python settlement_history_ghsl.py --list          # show plan + done/missing counts
  python settlement_history_ghsl.py --vrt           # (re)build per-layer VRT mosaics only
"""
from pathlib import Path
import argparse
import json
import os
import sys
import struct
import time
import zlib

import requests

BASE = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL"
UA = {"User-Agent": "hargawajar-research/0.1"}
OUT = str(Path(__file__).resolve().parents[2] / "data/lake/settlement_history/ghsl")
MANIFEST = os.path.join(OUT, "_manifest.json")
EPOCHS = [1975, 1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025, 2030]
ROWS, COLS = [9, 10, 11], [28, 29, 30, 31, 32, 33]
WGS_TILES = [f"R{r}_C{c}" for r in ROWS for c in COLS]
JAVA = ["R10_C29", "R10_C30"]  # lon 100..120, lat -10.9..-0.9: Java, Bali, S Sumatra, S Kalimantan
# Mollweide 1000 km tiles touching Indonesia (computed from the bbox; absent = ocean -> 404 recorded)
MOLL_TILES = [f"R{r}_C{c}" for r in (9, 10, 11) for c in range(28, 34)]
MOLL_JAVA = ["R10_C29", "R10_C30", "R11_C29", "R11_C30"]  # Java + Bali (lat < -8.1 falls in R11)

_last = [0.0]


def polite():
    dt = time.time() - _last[0]
    if dt < 1.0:
        time.sleep(1.0 - dt)
    _last[0] = time.time()


def load_manifest():
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_manifest(m):
    tmp = MANIFEST + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=1, sort_keys=True)
    os.replace(tmp, MANIFEST)


def layer(group, name, epoch, grid, ver="V1-0"):
    """-> (layer_dir_name, url_dir, file_stem)"""
    d = f"GHS_{name}_E{epoch}_GLOBE_R2023A_{grid}"
    v_ = ver.replace("-", "_")
    return d, f"{BASE}/GHS_{group}_GLOBE_R2023A/{d}/{ver}", f"{d}_{v_}"


def jobs_for(group, name, epochs, grid, tiles, ver="V1-0"):
    out = []
    for e in epochs:
        d, url, stem = layer(group, name, e, grid, ver)
        for t in tiles:
            out.append((d, f"{url}/tiles/{stem}_{t}.zip", f"{stem}_{t}"))
    return out


def rest(tiles, first):
    return [t for t in tiles if t not in first]


def plan():
    new_first = list(reversed(EPOCHS))
    P = []
    S3 = ("BUILT_S", "BUILT_S", new_first, "4326_3ss")
    PO = ("POP", "POP", new_first, "4326_3ss")
    ALL = JAVA + rest(WGS_TILES, JAVA)
    P.append(("1 BUILT_S 3ss, tile R10_C29 (Jakarta/W Java/S Sumatra)", jobs_for(*S3, ["R10_C29"])))
    # cheap national 1 km (30ss) fallback of the whole history: tiny files, done early
    P.append(("3 BUILT_S 30ss (1 km), all tiles", jobs_for("BUILT_S", "BUILT_S", new_first, "4326_30ss", ALL)))
    P.append(("2 BUILT_S 3ss, tile R10_C30 (C+E Java/Bali/S Kalimantan)", jobs_for(*S3, ["R10_C30"])))
    P.append(("4 SMOD 30ss, all tiles", jobs_for("SMOD", "SMOD", new_first, "4326_30ss", ALL, "V2-0")))
    P.append(("5 POP 30ss (1 km), all tiles", jobs_for("POP", "POP", new_first, "4326_30ss", ALL)))
    P.append(("6 BUILT_V 30ss (1 km), all tiles", jobs_for("BUILT_V", "BUILT_V", new_first, "4326_30ss", ALL)))
    P.append(("7 BUILT_S 3ss, rest of Indonesia", jobs_for(*S3, rest(WGS_TILES, JAVA))))
    P.append(("8 BUILT_V 3ss, all tiles", jobs_for("BUILT_V", "BUILT_V", new_first, "4326_3ss", ALL)))
    P.append(("9 POP 3ss, Java tiles", jobs_for(*PO, JAVA)))
    P.append(("10 BUILT_H ANBH+AGBH 2018 3ss", jobs_for("BUILT_H", "BUILT_H_ANBH", [2018], "4326_3ss", ALL)
              + jobs_for("BUILT_H", "BUILT_H_AGBH", [2018], "4326_3ss", ALL)))
    P.append(("11 POP 3ss, rest of Indonesia", jobs_for(*PO, rest(WGS_TILES, JAVA))))
    P.append(("12 BUILT_S NRES 3ss, all tiles", jobs_for("BUILT_S", "BUILT_S_NRES", new_first, "4326_3ss", ALL)))
    P.append(("13 BUILT_V NRES 3ss, all tiles", jobs_for("BUILT_V", "BUILT_V_NRES", new_first, "4326_3ss", ALL)))
    P.append(("14 BUILT_C MSZ+FUN 10 m, Java+Bali tiles", jobs_for("BUILT_C", "BUILT_C_MSZ", [2018], "54009_10", MOLL_JAVA)
              + jobs_for("BUILT_C", "BUILT_C_FUN", [2018], "54009_10", MOLL_JAVA)))
    P.append(("15 BUILT_C MSZ+FUN 10 m, rest of Indonesia", jobs_for("BUILT_C", "BUILT_C_MSZ", [2018], "54009_10", rest(MOLL_TILES, MOLL_JAVA))
              + jobs_for("BUILT_C", "BUILT_C_FUN", [2018], "54009_10", rest(MOLL_TILES, MOLL_JAVA))))
    return P


def is_done(m, d, stem):
    rec = m.get(stem)
    if not rec:
        return False
    if rec.get("status") == "absent":
        return True
    p = os.path.join(OUT, d, stem + ".tif")
    return os.path.exists(p) and os.path.getsize(p) == rec.get("tif_bytes")


def http(url, rng=None, stream=False):
    """GET with politeness + infinite retry on stalls/5xx. Returns response, or None on 404."""
    fails = 0
    while True:
        polite()
        try:
            r = requests.get(url, headers={**UA, **({"Range": rng} if rng else {})}, stream=stream, timeout=(30, 90))
            if r.status_code == 404:
                return None
            if r.status_code in (403, 429):
                print(f"BLOCKED {r.status_code} on {url} - stopping as per rules", flush=True)
                sys.exit(3)
            if r.status_code >= 500:
                raise requests.RequestException(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except (requests.RequestException, OSError) as ex:
            fails += 1
            print(f"  retry {fails}: {type(ex).__name__} {str(ex)[:90]}", flush=True)
            time.sleep(min(300, 10 * fails))


def zip_tif_member(url):
    """Read the remote zip's central directory -> (name, method, crc, csize, usize, local_hdr_offset)."""
    r = http(url, "bytes=-4096")
    if r is None:
        return None
    tail = r.content
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise RuntimeError("no zip EOCD in " + url)
    cd_size, cd_off = struct.unpack("<II", tail[i + 12:i + 20])
    total = int(r.headers["Content-Range"].rsplit("/", 1)[1]) if "Content-Range" in r.headers else len(tail)
    start = total - len(tail)
    if cd_off < start:
        cd = http(url, f"bytes={cd_off}-{cd_off + cd_size - 1}").content
    else:
        cd = tail[cd_off - start:cd_off - start + cd_size]
    j = 0
    while j < len(cd) and cd[j:j + 4] == b"PK\x01\x02":
        method, = struct.unpack("<H", cd[j + 10:j + 12])
        crc, csize, usize = struct.unpack("<III", cd[j + 16:j + 28])
        nlen, elen, clen = struct.unpack("<HHH", cd[j + 28:j + 34])
        off, = struct.unpack("<I", cd[j + 42:j + 46])
        name = cd[j + 46:j + 46 + nlen].decode("utf-8", "replace")
        if name.lower().endswith(".tif"):
            if csize == 0xFFFFFFFF or off == 0xFFFFFFFF:
                raise RuntimeError("zip64 member not supported: " + url)
            return name, method, crc, csize, usize, off
        j += 46 + nlen + elen + clen
    raise RuntimeError("no .tif in " + url)


def do_job(m, d, url, stem):
    ldir = os.path.join(OUT, d)
    os.makedirs(ldir, exist_ok=True)
    t0 = time.time()
    mem = zip_tif_member(url)
    if mem is None:
        m[stem] = {"status": "absent", "url": url}
        save_manifest(m)
        print(f"absent (404) {stem}", flush=True)
        return
    name, method, crc, csize, usize, off = mem
    if method not in (0, 8):
        raise RuntimeError(f"unsupported zip method {method} {url}")
    # local header: 30 bytes + name + extra, then csize bytes of data
    r = http(url, f"bytes={off}-{off + 29}")
    nlen, elen = struct.unpack("<HH", r.content[26:30])
    d0 = off + 30 + nlen + elen
    raw = os.path.join(ldir, stem + ".deflate.part")
    while True:  # resumable ranged download of the compressed member only
        have = os.path.getsize(raw) if os.path.exists(raw) else 0
        if have > csize:
            os.remove(raw)
            continue
        if have == csize:
            break
        try:
            r = http(url, f"bytes={d0 + have}-{d0 + csize - 1}", stream=True)
            with open(raw, "ab") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
            r.close()
        except (requests.RequestException, OSError) as ex:
            print(f"  stall at {os.path.getsize(raw)}/{csize}: {type(ex).__name__}", flush=True)
            time.sleep(10)
    tif = os.path.join(ldir, stem + ".tif")
    dec = zlib.decompressobj(-15) if method == 8 else None
    c = 0
    with open(raw, "rb") as fi, open(tif + ".part", "wb") as fo:
        while True:
            b = fi.read(1 << 20)
            if not b:
                break
            o = dec.decompress(b) if dec else b
            c = zlib.crc32(o, c)
            fo.write(o)
        if dec:
            o = dec.flush()
            c = zlib.crc32(o, c)
            fo.write(o)
    if c != crc or os.path.getsize(tif + ".part") != usize:
        os.remove(tif + ".part")
        os.remove(raw)
        raise RuntimeError(f"CRC/size mismatch for {stem} (compressed part deleted, rerun)")
    os.replace(tif + ".part", tif)
    os.remove(raw)
    m[stem] = {"status": "ok", "url": url, "member": name, "zip_member_bytes": csize, "tif_bytes": usize,
               "crc32": f"{crc:08x}", "fetched": time.strftime("%Y-%m-%d")}
    save_manifest(m)
    dt = time.time() - t0
    print(f"ok {stem}  {csize / 1e6:.2f} MB in {dt:.0f}s ({csize / 1e3 / max(dt, 1):.0f} kB/s)", flush=True)


def build_vrts():
    """One VRT mosaic per layer dir (same grid in all tiles) -> <layer>.vrt next to the dirs."""
    import rasterio
    from xml.sax.saxutils import escape
    for d in sorted(os.listdir(OUT)):
        ldir = os.path.join(OUT, d)
        if not os.path.isdir(ldir):
            continue
        tifs = sorted(f for f in os.listdir(ldir) if f.endswith(".tif"))
        if not tifs:
            continue
        info = []
        for f in tifs:
            with rasterio.open(os.path.join(ldir, f)) as s:
                info.append((f, s.bounds, s.width, s.height, s.res, s.dtypes[0], s.nodata, s.crs.to_wkt(),
                             s.block_shapes[0]))
        rx, ry = info[0][4]
        L = min(i[1].left for i in info); T = max(i[1].top for i in info)
        R = max(i[1].right for i in info); Bm = min(i[1].bottom for i in info)
        W = int(round((R - L) / rx)); H = int(round((T - Bm) / ry))
        gdt = {"uint8": "Byte", "uint16": "UInt16", "int16": "Int16", "uint32": "UInt32", "int32": "Int32",
               "float32": "Float32", "float64": "Float64"}[info[0][5]]
        nod = info[0][6]
        x = [f'<VRTDataset rasterXSize="{W}" rasterYSize="{H}">',
             f"<SRS>{escape(info[0][7])}</SRS>",
             f"<GeoTransform>{L!r}, {rx!r}, 0.0, {T!r}, 0.0, {-ry!r}</GeoTransform>",
             f'<VRTRasterBand dataType="{gdt}" band="1">']
        if nod is not None:
            x.append(f"<NoDataValue>{nod!r}</NoDataValue>")
        for f, b, w, h, _, _, _, _, bs in info:
            xo = int(round((b.left - L) / rx)); yo = int(round((T - b.top) / ry))
            x.append(f'<ComplexSource><SourceFilename relativeToVRT="1">{d}/{f}</SourceFilename><SourceBand>1</SourceBand>'
                     f'<SourceProperties RasterXSize="{w}" RasterYSize="{h}" DataType="{gdt}" BlockXSize="{bs[1]}" BlockYSize="{bs[0]}"/>'
                     f'<SrcRect xOff="0" yOff="0" xSize="{w}" ySize="{h}"/><DstRect xOff="{xo}" yOff="{yo}" xSize="{w}" ySize="{h}"/>'
                     + (f"<NODATA>{nod!r}</NODATA>" if nod is not None else "") + "</ComplexSource>")
        x.append("</VRTRasterBand></VRTDataset>")
        with open(os.path.join(OUT, d + ".vrt"), "w", encoding="utf-8") as fo:
            fo.write("\n".join(x))
        print(f"vrt {d}.vrt  {len(tifs)} tiles  {W}x{H}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", type=int, action="append", help="run only these phase numbers (repeatable)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--vrt", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if a.vrt:
        build_vrts()
        return
    m = load_manifest()
    for title, jobs in plan():
        num = int(title.split()[0])
        if a.phase and num not in a.phase:
            continue
        todo = [j for j in jobs if not is_done(m, j[0], j[2])]
        print(f"== phase {title}: {len(jobs) - len(todo)}/{len(jobs)} done", flush=True)
        if a.list:
            continue
        for d, url, stem in todo:
            do_job(m, d, url, stem)
    if not a.list:
        build_vrts()


if __name__ == "__main__":
    main()
