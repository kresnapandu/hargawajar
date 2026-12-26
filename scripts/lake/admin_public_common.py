"""Shared helpers for admin_public lake scripts: polite, resumable downloads."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parents[2]
LAKE = ROOT / "data" / "lake" / "admin_public"
UA = "hargawajar-research/0.1"
CLOUD_HOSTS = ("githubusercontent.com", "github.com", "amazonaws.com", "googleapis.com",
               "geodata.ucdavis.edu")
_last: dict[str, float] = {}
_session = requests.Session()
_session.headers["User-Agent"] = UA


def _wait(url: str) -> None:
    host = urlparse(url).netloc
    gap = 0.2 if host.endswith(CLOUD_HOSTS) else 1.1
    dt = time.time() - _last.get(host, 0)
    if dt < gap:
        time.sleep(gap - dt)
    _last[host] = time.time()


def get(url: str, **kw) -> requests.Response:
    _wait(url)
    kw.setdefault("timeout", 120)
    return _session.get(url, **kw)


def download(url: str, dest: Path, min_size: int = 1, retries: int = 3) -> str:
    """Download url -> dest via .part, resuming partial files. Returns status string."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size >= min_size:
        return "exists"
    part = dest.with_name(dest.name + ".part")
    for attempt in range(retries):
        try:
            have = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={have}-"} if have else {}
            _wait(url)
            with _session.get(url, stream=True, timeout=180, headers=headers) as r:
                if r.status_code in (403, 429):
                    return f"BLOCKED {r.status_code}"
                if r.status_code == 416:  # already complete
                    part.replace(dest)
                    return "ok"
                if r.status_code not in (200, 206):
                    return f"HTTP {r.status_code}"
                mode = "ab" if (have and r.status_code == 206) else "wb"
                with open(part, mode) as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            if part.stat().st_size < min_size:
                return f"too small ({part.stat().st_size} B)"
            part.replace(dest)
            return "ok"
        except Exception as e:  # network hiccup -> retry with Range
            print(f"  retry {attempt + 1}: {e}", file=sys.stderr)
            time.sleep(5)
    return "FAILED"


def fetch_all(items: list[tuple[str, Path]], min_size: int = 1) -> None:
    for url, dest in items:
        st = download(url, dest, min_size)
        size = dest.stat().st_size if dest.exists() else 0
        print(f"{st:12s} {size:>12,d}  {dest.relative_to(LAKE)}  <- {url}", flush=True)
