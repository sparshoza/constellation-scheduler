"""Measure time to first byte of /api/health on a deployed URL.

Usage: python scripts/coldstart.py <url> --runs N
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
import urllib.request


def ttfb(url: str, timeout: float = 30.0) -> tuple[int, float]:
    """Return (status, seconds until the first body byte arrives)."""
    start = time.perf_counter()
    with urllib.request.urlopen(url, timeout=timeout) as response:
        response.read(1)
        elapsed = time.perf_counter() - start
        return response.status, elapsed


def health_url(base: str) -> str:
    return base.rstrip("/") + "/api/health"


def format_table(rows: list[tuple[int, int, float]]) -> str:
    lines = ["run  status  ttfb_s"]
    lines += [f"{run:>3}  {status:>6}  {seconds:6.3f}" for run, status, seconds in rows]
    times = [seconds for _, _, seconds in rows]
    if times:
        lines.append(f"max {max(times):.3f}  median {statistics.median(times):.3f}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args(argv)
    rows = []
    for run in range(1, args.runs + 1):
        status, seconds = ttfb(health_url(args.url))
        rows.append((run, status, seconds))
    print(format_table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
