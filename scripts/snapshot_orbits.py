"""Download one CelesTrak orbit snapshot and pick the demo fleet from it.

Usage:
    python scripts/snapshot_orbits.py fetch [--root DIR]
    python scripts/snapshot_orbits.py select CSV [--out fleet.yaml] [--now ISO8601]

Policy: https://celestrak.org/usage-policy.php. At most one request per 2 hours, and any
non-200 response stops the run without writing a snapshot.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import yaml

URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=RESOURCE&FORMAT=CSV"
MIN_INTERVAL_S = 2 * 3600
INCLINATION_RANGE = (96.0, 99.0)
MEAN_MOTION_RANGE = (14.0, 15.5)
MAX_EPOCH_AGE_DAYS = 3.0
FLEET_SIZE = 40
MIN_FLEET_SIZE = 30

Getter = Callable[[str], tuple[int, str]]


class FetchRefused(RuntimeError):
    """The last request was under two hours ago."""


class FetchFailed(RuntimeError):
    """CelesTrak answered with something other than 200."""


class SelectionError(RuntimeError):
    """Too few satellites qualify."""


def http_get(url: str) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "constellation-scheduler"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as err:
        return err.code, ""


def fetch_snapshot(
    root: Path, getter: Getter = http_get, now: datetime | None = None, url: str = URL
) -> Path:
    root = Path(root)
    now = now or datetime.now(UTC)
    stamp = root / ".cache" / "last_fetch"
    if stamp.exists() and time.time() - stamp.stat().st_mtime < MIN_INTERVAL_S:
        raise FetchRefused("last fetch was under 2 hours ago; not contacting CelesTrak")
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(now.isoformat(), encoding="utf-8")  # record the attempt before the request
    status, text = getter(url)
    if status != 200:
        raise FetchFailed(f"CelesTrak returned HTTP {status}; stopping, no snapshot written")
    out = root / "fixtures" / "orbits" / f"resource-{now:%Y%m%d}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    return out


def _parse_epoch(text: str) -> datetime:
    epoch = datetime.fromisoformat(text)
    return epoch.replace(tzinfo=UTC) if epoch.tzinfo is None else epoch


def select_fleet(
    csv_text: str,
    now: datetime,
    count: int = FLEET_SIZE,
    minimum: int = MIN_FLEET_SIZE,
) -> list[dict]:
    """Pick sun-synchronous satellites with a fresh epoch, ordered by NORAD id."""
    found: dict[int, dict] = {}
    for rec in csv.DictReader(io.StringIO(csv_text)):
        try:
            incl = float(rec["INCLINATION"])
            mean_motion = float(rec["MEAN_MOTION"])
            norad = int(rec["NORAD_CAT_ID"])
            age_days = abs((now - _parse_epoch(rec["EPOCH"])).total_seconds()) / 86400.0
        except (KeyError, ValueError):
            continue
        if not INCLINATION_RANGE[0] <= incl <= INCLINATION_RANGE[1]:
            continue
        if not MEAN_MOTION_RANGE[0] <= mean_motion <= MEAN_MOTION_RANGE[1]:
            continue
        if age_days > MAX_EPOCH_AGE_DAYS:
            continue
        found.setdefault(norad, rec)
    ids = sorted(found)[:count]
    if len(ids) < minimum:
        raise SelectionError(f"only {len(ids)} satellites qualify, need at least {minimum}")
    return [{"sat_id": f"SAT-{i:02d}", "norad": norad} for i, norad in enumerate(ids, start=1)]


def main(argv: list[str] | None = None, getter: Getter = http_get) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    fetch = sub.add_parser("fetch")
    fetch.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    select = sub.add_parser("select")
    select.add_argument("csv")
    select.add_argument("--out", default="fixtures/orbits/fleet.yaml")
    select.add_argument("--now", default=None)
    args = parser.parse_args(argv)

    try:
        if args.cmd == "fetch":
            path = fetch_snapshot(Path(args.root), getter=getter)
            print(f"wrote {path}")
        else:
            now = _parse_epoch(args.now) if args.now else datetime.now(UTC)
            text = Path(args.csv).read_text(encoding="utf-8")
            fleet = select_fleet(text, now)
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(yaml.safe_dump(fleet, sort_keys=False), encoding="utf-8", newline="\n")
            print(f"wrote {out} with {len(fleet)} satellites")
    except (FetchRefused, FetchFailed, SelectionError) as err:
        print(str(err), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
