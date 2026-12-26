"""Shared extractor for Overture Maps GeoParquet -> local GeoParquet (Indonesia bbox).

Used by the overture_<theme>.py scripts. Not meant to be run directly.

How it works
- Reads the release's STAC item index (collections.parquet, one row per remote
  parquet file with its bbox) and keeps only files whose bbox intersects Indonesia.
- For each such file runs one DuckDB query over anonymous S3 (httpfs), filtered on
  the per-row `bbox` struct so only matching row groups are downloaded, and writes
  one local zstd GeoParquet per remote file.
- Resumable: output is written to `<name>.parquet.part` then renamed; a finished
  output file is skipped on re-run.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

import duckdb

UA = "hargawajar-research/0.1"
STAC_ROOT = "https://stac.overturemaps.org"
DEFAULT_RELEASE = "2026-11-18.0"  # latest per STAC catalog on 2026-12-10
# Indonesia bbox (RULES.md)
XMIN, XMAX, YMIN, YMAX = 94.5, 141.5, -11.5, 6.5

ROOT = Path(__file__).resolve().parents[2]
LAKE = ROOT / "data" / "lake" / "overture"

BBOX_WHERE = (
    f"bbox.xmin <= {XMAX} AND bbox.xmax >= {XMIN} "
    f"AND bbox.ymin <= {YMAX} AND bbox.ymax >= {YMIN}"
)


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def latest_release() -> str:
    return json.loads(_get(f"{STAC_ROOT}/catalog.json"))["latest"]


def stac_index(release: str) -> Path:
    d = LAKE / "_stac"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"collections_{release}.parquet"
    if not p.exists() or p.stat().st_size == 0:
        tmp = p.with_suffix(".parquet.part")
        tmp.write_bytes(_get(f"{STAC_ROOT}/{release}/collections.parquet"))
        tmp.replace(p)
    return p


def connect(threads: int | None = None) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(config={"custom_user_agent": UA})
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial;")
    con.execute("SET s3_region='us-west-2'; SET s3_access_key_id=''; SET s3_secret_access_key='';")
    con.execute("SET http_retries=8; SET http_retry_wait_ms=2000; SET http_timeout=120000;")
    con.execute("SET preserve_insertion_order=false; SET enable_progress_bar=false;")
    if threads:
        con.execute(f"SET threads={threads}")
    return con


def remote_files(con, release: str, type_: str) -> list[tuple[str, str, int, int]]:
    """[(item_id, s3_url, file_size, num_rows)] for files intersecting Indonesia."""
    idx = stac_index(release).as_posix()
    return con.execute(
        f"""SELECT id, assets.aws.alternate.s3.href, assets.aws."file:size", num_rows
            FROM read_parquet('{idx}')
            WHERE collection = ? AND {BBOX_WHERE} ORDER BY id""",
        [type_],
    ).fetchall()


def extract(theme: str, type_: str, release: str = DEFAULT_RELEASE,
            select: str = "*", extra_where: str = "", out_name: str | None = None,
            threads: int | None = None) -> Path:
    """Extract one Overture type. Returns output directory."""
    out_dir = LAKE / theme / (out_name or type_)
    out_dir.mkdir(parents=True, exist_ok=True)
    con = connect(threads)
    files = remote_files(con, release, type_)
    if not files:
        print(f"[{type_}] no remote file intersects the Indonesia bbox", flush=True)
        return out_dir
    where = BBOX_WHERE + (f" AND ({extra_where})" if extra_where else "")
    manifest_p = out_dir / "_manifest.json"
    manifest = json.loads(manifest_p.read_text()) if manifest_p.exists() else {}
    manifest.update({"release": release, "theme": theme, "type": type_,
                     "bbox": [XMIN, YMIN, XMAX, YMAX], "select": select,
                     "extra_where": extra_where})
    manifest.setdefault("files", {})
    print(f"[{type_}] {len(files)} remote files, "
          f"{sum(f[2] for f in files)/1e9:.2f} GB remote (upper bound)", flush=True)
    for item_id, url, size, _nrows in files:
        out = out_dir / f"{type_}_{item_id}.parquet"
        done = manifest["files"].get(out.name)
        if done and (done["rows"] == 0 or (out.exists() and out.stat().st_size == done["bytes"])):
            print(f"[{type_}] skip {out.name} (done, {done['rows']:,} rows)", flush=True)
            continue
        tmp = out.with_suffix(".parquet.part")
        tmp.unlink(missing_ok=True)
        t0 = time.time()
        for attempt in range(1, 6):
            try:
                n = con.execute(
                    f"""COPY (SELECT {select} FROM read_parquet('{url}') WHERE {where})
                        TO '{tmp.as_posix()}'
                        (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)"""
                ).fetchone()[0]
                break
            except Exception as e:  # network hiccup -> retry
                print(f"[{type_}] {item_id} attempt {attempt} failed: {str(e)[:300]}", flush=True)
                tmp.unlink(missing_ok=True)
                if attempt == 5:
                    raise
                time.sleep(10 * attempt)
        if n == 0:  # remote file's bbox touches ours but no row does: keep no empty file
            tmp.unlink(missing_ok=True)
            out.unlink(missing_ok=True)
        else:
            tmp.replace(out)
        manifest["files"][out.name] = {"source": url, "source_bytes": size, "rows": n,
                                       "bytes": out.stat().st_size if n else 0}
        manifest_p.write_text(json.dumps(manifest, indent=1))
        print(f"[{type_}] {out.name}: {n:,} rows, {manifest['files'][out.name]['bytes']/1e6:.1f} MB, "
              f"{time.time()-t0:.0f}s", flush=True)
    total = sum(v["rows"] for v in manifest["files"].values())
    print(f"[{type_}] done: {total:,} rows in {len(manifest['files'])} files", flush=True)
    return out_dir


def main(theme: str, types: list[str], **kw) -> None:
    """CLI: [--release X|latest] [type ...]  (default: all `types`)."""
    args = sys.argv[1:]
    release = DEFAULT_RELEASE
    if "--release" in args:
        i = args.index("--release")
        release = args[i + 1]
        del args[i:i + 2]
        if release == "latest":
            release = latest_release()
    for t in (args or types):
        extract(theme, t, release=release, **kw)
