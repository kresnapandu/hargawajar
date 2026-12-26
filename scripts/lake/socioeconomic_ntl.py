"""Annual night-time-light composites clipped to the Indonesia bbox. Resumable.

Sources (both open, no login):
  li    - Li, Zhou et al. harmonised DMSP/VIIRS global NTL 1992-2024 (figshare article 9828827)
  chen  - Chen et al. global NPP-VIIRS-like NTL Version 2, 1992-2025 (Harvard Dataverse
          doi:10.7910/DVN/YGIVCD)
Each global file is downloaded to _tmp, clipped (rasterio window), written as
<dataset>/<original_name>_IDN.tif (deflate) and the global file deleted.
Usage: python socioeconomic_ntl.py [li|chen ...]
"""
import os
import re
import struct
import subprocess
import sys
import zipfile

import rasterio
from rasterio.windows import from_bounds

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from socioeconomic__common import BBOX, LAKE, download, get  # noqa: E402


# optional env NTL_YEARS=1992-2008 restricts chen() so two processes can run on disjoint ranges
YEARS = tuple(int(x) for x in os.environ.get("NTL_YEARS", "1900-2100").split("-"))


def clip(src_path, dst):
    with rasterio.open(src_path) as src:
        win = from_bounds(*BBOX, transform=src.transform).round_offsets().round_lengths()
        data = src.read(window=win)
        prof = src.profile.copy()
        prof.update(driver="GTiff", height=data.shape[1], width=data.shape[2],
                    transform=src.window_transform(win), compress="deflate", tiled=True,
                    blockxsize=512, blockysize=512, BIGTIFF="IF_SAFER")
        if data.dtype.kind == "f":
            prof["predictor"] = 3
        else:
            prof["predictor"] = 2
        with rasterio.open(dst + ".part", "w", **prof) as out:
            out.write(data)
            out.update_tags(**src.tags())
    os.replace(dst + ".part", dst)
    print(f"clip  {os.path.basename(dst)} {data.shape} {data.dtype} max={data.max()}", flush=True)


TAIL = 96 << 20
TSIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8}
TFMT = {3: "H", 4: "I", 12: "d", 16: "Q", 17: "q", 18: "Q", 1: "B"}


def _skip_copy(f, n, out=None):
    while n > 0:
        b = f.read(min(n, 8 << 20))
        if not b:
            raise IOError("unexpected EOF in zip member")
        if out is not None:
            out.write(b)
        n -= len(b)


def sparse_extract(zpath, member, sparse):
    """Copy only the bytes rasterio needs for the BBOX rows of a (Big)TIFF zip member into a sparse file."""
    with zipfile.ZipFile(zpath) as zf:
        total = zf.getinfo(member).file_size
        with zf.open(member) as f:
            head = f.read(16 << 20)
            if head[:4] != b"II+\x00":
                raise RuntimeError("not a little-endian BigTIFF")
            ifd = struct.unpack("<Q", head[8:16])[0]
            t0 = max(len(head), min(ifd, total - TAIL)) if ifd >= len(head) else max(len(head), total - (1 << 20))
            _skip_copy(f, t0 - len(head))
            tail = f.read()

        def at(off, n):
            if off + n <= len(head):
                return head[off:off + n]
            if off < t0:
                raise RuntimeError(f"TIFF structure at {off} outside captured tail (start {t0})")
            return tail[off - t0:off - t0 + n]

        n = struct.unpack("<Q", at(ifd, 8))[0]
        tags = {}
        for i in range(n):
            e = at(ifd + 8 + 20 * i, 20)
            tag, typ, cnt = struct.unpack("<HHQ", e[:12])
            size = TSIZE[typ] * cnt
            raw = e[12:12 + size] if size <= 8 else at(struct.unpack("<Q", e[12:20])[0], size)
            if typ in TFMT:
                tags[tag] = struct.unpack("<%d%s" % (cnt, TFMT[typ]), raw)
        w, h = tags[256][0], tags[257][0]
        sy, ty = tags[33550][1], tags[33922][4]
        r0 = max(0, int((ty - BBOX[3]) / sy) - 2)
        r1 = min(h - 1, int((ty - BBOX[1]) / sy) + 2)
        if 322 in tags:  # tiled
            tw, tl = tags[322][0], tags[323][0]
            across = -(-w // tw)
            idx = range((r0 // tl) * across, (r1 // tl + 1) * across)
            offs, cnts = tags[324], tags[325]
        else:
            rps = tags.get(278, (h,))[0]
            idx = range(r0 // rps, r1 // rps + 1)
            offs, cnts = tags[273], tags[279]
        lo = min(offs[i] for i in idx if cnts[i])
        hi = max(offs[i] + cnts[i] for i in idx)
        if os.path.exists(sparse):
            os.remove(sparse)
        open(sparse, "wb").close()
        subprocess.run(["fsutil", "sparse", "setflag", sparse], capture_output=True)
        with open(sparse, "r+b") as out:
            out.truncate(total)
            out.write(head)
            out.seek(t0)
            out.write(tail)
            del tail
            if hi > t0:
                hi = t0
            with zf.open(member) as f:
                _skip_copy(f, lo)
                out.seek(lo)
                _skip_copy(f, hi - lo, out)
        print(f"sparse {member}: {w}x{h} compression={tags.get(259)} rows {r0}-{r1} "
              f"copied {(hi - lo) / 1e6:.0f} MB of {total / 1e6:.0f} MB", flush=True)


def li():
    out = os.path.join(LAKE, "ntl_harmonized_li_1992_2024")
    tmp = os.path.join(out, "_tmp")
    art = get("https://api.figshare.com/v2/articles/9828827").json()
    for f in art["files"]:
        if not f["name"].lower().endswith(".tif"):
            continue
        dst = os.path.join(out, f["name"][:-4] + "_IDN.tif")
        if os.path.exists(dst):
            continue
        g = os.path.join(tmp, f["name"])
        if download(f["download_url"], g, expected_size=f["size"]):
            clip(g, dst)
            os.remove(g)


def chen():
    out = os.path.join(LAKE, "ntl_viirs_like_chen_1992_2025")
    tmp = os.path.join(out, "_tmp%d" % YEARS[0])
    meta = get("https://dataverse.harvard.edu/api/datasets/:persistentId/"
               "?persistentId=doi:10.7910/DVN/YGIVCD").json()["data"]["latestVersion"]
    files = sorted(meta["files"], key=lambda x: x["dataFile"]["filename"], reverse=True)
    for f in files:
        df = f["dataFile"]
        m = re.match(r"(\d{4})_Version2\.zip$", df["filename"])
        if not m:
            continue
        year = m.group(1)
        if not (YEARS[0] <= int(year) <= YEARS[1]):
            continue
        dst = os.path.join(out, f"NPP_VIIRS_like_V2_{year}_IDN.tif")
        if os.path.exists(dst):
            continue
        z = os.path.join(tmp, df["filename"])
        url = f"https://dataverse.harvard.edu/api/access/datafile/{df['id']}"
        if not download(url, z, expected_size=df["filesize"]):
            continue
        with zipfile.ZipFile(z) as zf:
            tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
        if len(tifs) != 1:
            print("WARNING: expected 1 tif, got", tifs)
        # the zip holds a 10-12 GB GeoTIFF: build a sparse local copy holding only header, IFD
        # and the strips/tiles of the Indonesia rows (2 streaming passes), then clip with rasterio
        sparse = os.path.join(tmp, f"sparse_{year}.tif")
        sparse_extract(z, tifs[0], sparse)
        clip(sparse, dst)
        os.remove(sparse)
        os.remove(z)


if __name__ == "__main__":
    for k in (sys.argv[1:] or ["li", "chen"]):
        {"li": li, "chen": chen}[k]()
