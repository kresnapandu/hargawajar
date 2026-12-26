"""Shared helpers for hazard_terrain_* download scripts (resumable HTTP fetch).

Plain Python + requests. Files are streamed to `<name>.part` and renamed when the
byte count matches Content-Length; an existing `.part` is continued with an HTTP Range
request when the server supports it. Existing files with the right size are skipped.
"""
from __future__ import annotations

import csv
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

UA = "hargawajar-research/0.1"
LAKE = Path(__file__).resolve().parents[2] / "data/lake/hazard_terrain"
# Indonesia bounding box (RULES.md)
LON_MIN, LON_MAX, LAT_MIN, LAT_MAX = 94.5, 141.5, -11.5, 6.5

_local = threading.local()
_host_lock = threading.Lock()
_host_last: dict[str, float] = {}


def session() -> requests.Session:
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = UA
        _local.s = s
    return s


def throttle(host: str, min_interval: float) -> None:
    """Global (cross-thread) minimum interval between requests to one host."""
    if min_interval <= 0:
        return
    with _host_lock:
        now = time.monotonic()
        wait = _host_last.get(host, 0.0) + min_interval - now
        if wait > 0:
            time.sleep(wait)
        _host_last[host] = time.monotonic()


def fetch(url: str, dest: Path, min_interval: float = 0.0, retries: int = 4,
          timeout: int = 120, missing_ok: bool = True) -> tuple[str, int]:
    """Download url -> dest. Returns (status, size).

    status: 'skip' (already complete), 'ok', 'missing' (404), 'blocked' (403/429),
    'error:<msg>'.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    host = url.split("/")[2]
    part = dest.with_name(dest.name + ".part")
    last = ""
    for attempt in range(retries):
        try:
            throttle(host, min_interval)
            have = part.stat().st_size if part.exists() else 0
            hdrs = {"Range": f"bytes={have}-"} if have > 0 else {}
            with session().get(url, stream=True, timeout=timeout, headers=hdrs) as r:
                if r.status_code == 416:  # stale/complete .part: start over
                    part.unlink(missing_ok=True)
                    raise IOError("416 on resume; restarting")
                if r.status_code == 404:
                    return ("missing", 0) if missing_ok else ("error:404", 0)
                if r.status_code in (401, 403, 429):
                    return (f"blocked:{r.status_code}", 0)
                r.raise_for_status()
                total = r.headers.get("Content-Length")
                enc = r.headers.get("Content-Encoding")
                total_i = int(total) if (total and not enc) else None
                resumed = r.status_code == 206 and have > 0
                if resumed:  # Content-Range: bytes a-b/TOTAL
                    cr = r.headers.get("Content-Range", "")
                    total_i = int(cr.rsplit("/", 1)[1]) if "/" in cr and                         cr.rsplit("/", 1)[1].isdigit() else None
                if dest.exists() and (total_i is None or dest.stat().st_size == total_i) \
                        and dest.stat().st_size > 0:
                    return ("skip", dest.stat().st_size)
                n = have if resumed else 0
                with open(part, "ab" if resumed else "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        n += len(chunk)
                if total_i is not None and n != total_i:
                    raise IOError(f"short read {n}/{total_i}")
            os.replace(part, dest)
            return ("ok", n)
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            time.sleep(3 * (attempt + 1))
    return (f"error:{last[:200]}", 0)


def fetch_many(jobs: list[tuple[str, Path]], workers: int = 8, min_interval: float = 0.0,
               manifest: Path | None = None, label: str = "") -> dict[str, int]:
    """jobs = [(url, dest)]. Writes/overwrites manifest CSV (url, path, status, bytes)."""
    counts: dict[str, int] = {}
    rows = []
    total_bytes = 0
    t0 = time.time()
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fetch, u, d, min_interval): (u, d) for u, d in jobs}
        for i, fut in enumerate(as_completed(futs), 1):
            u, d = futs[fut]
            st, n = fut.result()
            key = st.split(":")[0]
            counts[key] = counts.get(key, 0) + 1
            total_bytes += n
            rows.append((u, str(d), st, n))
            if st.startswith(("error", "blocked")):
                print(f"[{label}] {st} {u}", flush=True)
            if i % 25 == 0 or i == len(jobs):
                print(f"[{label}] {i}/{len(jobs)} {counts} {total_bytes/1e9:.2f} GB "
                      f"{time.time()-t0:.0f}s", flush=True)
    if manifest:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        with open(manifest, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["url", "path", "status", "bytes"])
            w.writerows(sorted(rows))
    return counts


def deg_tiles(step: int = 1, lon0: float = LON_MIN, lon1: float = LON_MAX,
              lat0: float = LAT_MIN, lat1: float = LAT_MAX, origin_lat: int = 0,
              origin_lon: int = 0):
    """Yield (lat_sw, lon_sw) integer SW corners of step-degree tiles intersecting bbox."""
    import math
    la = math.floor((lat0 - origin_lat) / step) * step + origin_lat
    while la < lat1:
        lo = math.floor((lon0 - origin_lon) / step) * step + origin_lon
        while lo < lon1:
            yield la, lo
            lo += step
        la += step


def ns(lat: int, width: int = 2) -> str:
    return f"{'N' if lat >= 0 else 'S'}{abs(lat):0{width}d}"


def ew(lon: int, width: int = 3) -> str:
    return f"{'E' if lon >= 0 else 'W'}{abs(lon):0{width}d}"


def clip_remote(url: str, dest: Path, strip: int = 512, pause: float = 1.0) -> str:
    """Pixel-identical clip of a remote GeoTIFF (EPSG:4326) to the Indonesia bbox.

    Reads only the needed window through HTTP range requests (GDAL /vsicurl), window snapped
    outward to the source block grid; writes tiled deflate GeoTIFF to .part then renames.
    """
    import rasterio
    from rasterio.windows import Window

    os.environ.setdefault("GDAL_HTTP_USERAGENT", UA)
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
    os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "10")
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return "skip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with rasterio.open("/vsicurl/" + url) as src:
        t = src.transform
        bx, by = src.block_shapes[0][1], src.block_shapes[0][0]
        bx = bx if bx < src.width else 1
        c0 = max(0, int((LON_MIN - t.c) / t.a) // bx * bx)
        c1 = min(src.width, -(-int((LON_MAX - t.c) / t.a + 1) // bx) * bx)
        r0 = max(0, int((t.f - LAT_MAX) / -t.e) // by * by)
        r1 = min(src.height, -(-int((t.f - LAT_MIN) / -t.e + 1) // by) * by)
        w, h = c1 - c0, r1 - r0
        prof = src.profile.copy()
        prof.update(width=w, height=h, transform=src.window_transform(Window(c0, r0, w, h)),
                    tiled=True, blockxsize=256, blockysize=256, compress="deflate",
                    BIGTIFF="IF_SAFER")
        with rasterio.open(part, "w", **prof) as dst:
            dst.update_tags(**src.tags())
            dst.update_tags(SOURCE_URL=url, CLIP="Indonesia bbox window, pixel-identical")
            try:
                dst.write_colormap(1, src.colormap(1))
            except Exception:  # noqa: BLE001
                pass
            for r in range(0, h, strip):
                n = min(strip, h - r)
                for b in range(1, src.count + 1):
                    dst.write(src.read(b, window=Window(c0, r0 + r, w, n)), b,
                              window=Window(0, r, w, n))
                time.sleep(pause)
    os.replace(part, dest)
    return f"ok {dest.stat().st_size}"


if __name__ == "__main__":
    print(len(list(deg_tiles(1))), "1-degree tiles;", len(list(deg_tiles(3))), "3-degree tiles")
    sys.exit(0)
