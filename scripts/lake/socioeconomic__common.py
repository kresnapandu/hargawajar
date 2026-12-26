"""Shared helpers for the socioeconomic lake scripts (resumable downloads, bbox)."""
from pathlib import Path
import os
import sys
import time

import requests

UA = "hargawajar-research/0.1"
LAKE = str(Path(__file__).resolve().parents[2] / "data/lake/socioeconomic")
# Indonesia bbox (lon_min, lat_min, lon_max, lat_max)
BBOX = (94.5, -11.5, 141.5, 6.5)

_session = requests.Session()
_session.headers["User-Agent"] = UA
_last = {}


def polite(host, gap=1.0):
    t = _last.get(host, 0)
    wait = gap - (time.time() - t)
    if wait > 0:
        time.sleep(wait)
    _last[host] = time.time()


def get(url, gap=1.0, **kw):
    host = url.split("/")[2]
    polite(host, gap)
    kw.setdefault("timeout", 120)
    return _session.get(url, **kw)


def download(url, dest, expected_size=None, gap=1.0, retries=5, min_size=1):
    """Download url -> dest via dest.part with HTTP Range resume. Returns True if fetched/skipped ok."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(dest):
        sz = os.path.getsize(dest)
        if (expected_size is None and sz >= min_size) or sz == expected_size:
            print(f"skip  {os.path.basename(dest)} ({sz:,} B)")
            return True
        print(f"size mismatch for {dest}: {sz} != {expected_size}, refetching")
        os.remove(dest)
    part = dest + ".part"
    host = url.split("/")[2]
    for attempt in range(retries):
        try:
            have = os.path.getsize(part) if os.path.exists(part) else 0
            headers = {"Range": f"bytes={have}-"} if have else {}
            polite(host, gap)
            with _session.get(url, headers=headers, stream=True, timeout=(30, 300)) as r:
                if r.status_code == 416 and have:
                    break
                if r.status_code in (401, 403, 429):
                    print(f"BLOCKED {r.status_code} {url}")
                    return False
                r.raise_for_status()
                mode = "ab" if (have and r.status_code == 206) else "wb"
                if mode == "wb":
                    have = 0
                t0 = time.time()
                with open(part, mode) as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                        have += len(chunk)
                dt = max(time.time() - t0, 1e-3)
            if expected_size is not None and have != expected_size:
                # HDX-reported sizes are sometimes stale; trust Content-Length of full fetch
                cl = r.headers.get("Content-Length")
                if mode == "wb" and cl and int(cl) == have:
                    pass
                elif have < (expected_size or 0):
                    raise IOError(f"short read {have} < {expected_size}")
            os.replace(part, dest)
            print(f"got   {os.path.basename(dest)} ({have:,} B, {dt:.0f}s)")
            sys.stdout.flush()
            return True
        except Exception as e:  # noqa
            print(f"retry {attempt + 1}/{retries} {url}: {e}")
            time.sleep(5 * (attempt + 1))
    if os.path.exists(part) and os.path.getsize(part) >= min_size and expected_size is None:
        os.replace(part, dest)
        return True
    print(f"FAILED {url}")
    return False
