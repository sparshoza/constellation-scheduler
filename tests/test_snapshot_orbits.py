from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from scripts import snapshot_orbits as so

HEADER = (
    "OBJECT_NAME,OBJECT_ID,EPOCH,MEAN_MOTION,ECCENTRICITY,INCLINATION,RA_OF_ASC_NODE,"
    "ARG_OF_PERICENTER,MEAN_ANOMALY,EPHEMERIS_TYPE,CLASSIFICATION_TYPE,NORAD_CAT_ID,"
    "ELEMENT_SET_NO,REV_AT_EPOCH,BSTAR,MEAN_MOTION_DOT,MEAN_MOTION_DDOT"
)
NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)


def row(norad, epoch="2026-12-03T06:00:00.000000", incl=98.2, mm=14.8, name=None):
    name = name or f"OBJ {norad}"
    return (
        f"{name},2020-001A,{epoch},{mm},0.0001,{incl},10.0,90.0,270.0,0,U,{norad},999,100,"
        "0.0001,0.0000001,0"
    )


def csv_of(*rows):
    return "\n".join([HEADER, *rows]) + "\n"


def test_refuses_when_last_fetch_is_recent(tmp_path):
    cache = tmp_path / ".cache"
    cache.mkdir()
    (cache / "last_fetch").write_text("x", encoding="utf-8")
    calls = []

    def getter(url):
        calls.append(url)
        return 200, csv_of(row(1))

    with pytest.raises(so.FetchRefused):
        so.fetch_snapshot(tmp_path, getter=getter, now=NOW)
    assert calls == []
    assert so.main(["fetch", "--root", str(tmp_path)], getter=getter) != 0
    assert calls == []


def test_fetches_when_last_fetch_is_old(tmp_path):
    cache = tmp_path / ".cache"
    cache.mkdir()
    stamp = cache / "last_fetch"
    stamp.write_text("x", encoding="utf-8")
    old = time.time() - 3 * 3600
    os.utime(stamp, (old, old))
    path = so.fetch_snapshot(tmp_path, getter=lambda u: (200, csv_of(row(1))), now=NOW)
    assert path.exists()


def test_non_200_stops_and_writes_nothing(tmp_path):
    def getter(url):
        return 403, "denied"

    with pytest.raises(so.FetchFailed):
        so.fetch_snapshot(tmp_path, getter=getter, now=NOW)
    assert so.main(["fetch", "--root", str(tmp_path)], getter=getter) != 0
    assert not list((tmp_path / "fixtures" / "orbits").glob("*.csv"))


def test_failed_attempt_still_blocks_retry(tmp_path):
    with pytest.raises(so.FetchFailed):
        so.fetch_snapshot(tmp_path, getter=lambda u: (503, ""), now=NOW)
    calls = []

    def getter(url):
        calls.append(url)
        return 200, csv_of(row(1))

    with pytest.raises(so.FetchRefused):
        so.fetch_snapshot(tmp_path, getter=getter, now=NOW)
    assert calls == []


def test_200_writes_csv_and_stamp(tmp_path):
    seen = []

    def getter(url):
        seen.append(url)
        return 200, csv_of(row(1))

    path = so.fetch_snapshot(tmp_path, getter=getter, now=NOW)
    assert path == tmp_path / "fixtures" / "orbits" / "resource-20261203.csv"
    assert path.read_text(encoding="utf-8") == csv_of(row(1))
    assert (tmp_path / ".cache" / "last_fetch").exists()
    assert seen == ["https://celestrak.org/NORAD/elements/gp.php?GROUP=RESOURCE&FORMAT=CSV"]


def test_select_filters_and_sorts():
    rows = [
        row(50, name="B"),
        row(10, name="A"),
        row(30, incl=51.6),  # not sun-synchronous
        row(31, mm=13.0),  # too slow
        row(32, mm=15.9),  # too fast
        row(33, epoch="2026-11-20T00:00:00.000000"),  # stale epoch
        row(34, epoch="2026-12-10T00:00:00.000000"),  # too far in the future
        row(20, incl=96.0, mm=14.0),  # boundary, included
        row(20, incl=96.0, mm=14.0),  # duplicate id, kept once
    ]
    picked = so.select_fleet(csv_of(*rows), NOW, count=40, minimum=1)
    assert [p["norad"] for p in picked] == [10, 20, 50]
    assert [p["sat_id"] for p in picked] == ["SAT-01", "SAT-02", "SAT-03"]


def test_select_caps_count_and_rejects_small_fleet():
    rows = [row(100 + i) for i in range(45)]
    assert len(so.select_fleet(csv_of(*rows), NOW, count=40)) == 40
    with pytest.raises(so.SelectionError):
        so.select_fleet(csv_of(*rows[:5]), NOW, count=40, minimum=30)


def test_select_takes_all_when_between_minimum_and_count():
    rows = [row(100 + i) for i in range(33)]
    assert len(so.select_fleet(csv_of(*rows), NOW, count=40, minimum=30)) == 33


def test_select_cli_writes_fleet_yaml(tmp_path):
    csv_path = tmp_path / "resource-20261203.csv"
    csv_path.write_text(csv_of(*[row(100 + i) for i in range(31)]), encoding="utf-8")
    out = tmp_path / "fleet.yaml"
    code = so.main(
        ["select", str(csv_path), "--out", str(out), "--now", "2026-12-03T12:00:00+00:00"]
    )
    assert code == 0
    data = yaml.safe_load(Path(out).read_text(encoding="utf-8"))
    assert len(data) == 31
    assert data[0] == {"sat_id": "SAT-01", "norad": 100}
