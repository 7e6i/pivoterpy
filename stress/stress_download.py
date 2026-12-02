#!/usr/bin/env python3
"""Download the SNAP graphs used by the stress suite.

Edit ``GRAPHS`` below, then run:

    python stress/stress_download.py

Existing files are skipped unless ``FORCE`` is set. Both the compressed
``.gz`` file and an already-unpacked ``.txt`` count as present; the runner
accepts either.
"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

# name -> URL
GRAPHS = {
    "com-dblp": "https://snap.stanford.edu/data/bigdata/communities/com-dblp.ungraph.txt.gz",
    "as-skitter": "https://snap.stanford.edu/data/as-skitter.txt.gz",
    "com-lj": "https://snap.stanford.edu/data/bigdata/communities/com-lj.ungraph.txt.gz",
    "com-orkut": "https://snap.stanford.edu/data/bigdata/communities/com-orkut.ungraph.txt.gz",
    # Extreme-scale (~33 GB compressed); uncomment when you have the space.
    # "com-friendster": "https://snap.stanford.edu/data/bigdata/communities/com-friendster.ungraph.txt.gz",
}

FORCE = False
CHUNK = 1 << 20


def target_path(url: str) -> Path:
    return DATA_DIR / url.rsplit("/", 1)[-1]


def existing_path(url: str) -> Path | None:
    """Return the compressed or unpacked file if it is already on disk."""
    target = target_path(url)
    candidates = [target]
    if target.suffix == ".gz":
        candidates.append(target.with_suffix(""))
    for path in candidates:
        if path.exists():
            return path
    return None


def human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024.0
    raise AssertionError("unreachable")


def download(url: str) -> Path:
    target = target_path(url)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    request = urllib.request.Request(
        url, headers={"User-Agent": "pivoterpy-stress/1.0"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        partial = target.with_name(target.name + ".part")
        done = 0
        with open(partial, "wb") as fh:
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if total:
                    pct = 100.0 * done / total
                    print(
                        f"\r  {pct:5.1f}%  {human_size(done)} / {human_size(total)}",
                        end="",
                        flush=True,
                    )
                else:
                    print(f"\r  {human_size(done)}", end="", flush=True)
        print()
    partial.replace(target)
    return target


def main() -> int:
    failures = 0
    for name, url in GRAPHS.items():
        found = existing_path(url)
        if found is not None and not FORCE:
            print(f"skip {name}: {found} already exists")
            continue

        print(f"download {name}: {url}")
        try:
            path = download(url)
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"failed {name}: {type(exc).__name__}: {exc}", file=sys.stderr)
            failures += 1
        else:
            print(f"  saved {path}")

    if failures:
        print(f"\n{failures} download(s) failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
