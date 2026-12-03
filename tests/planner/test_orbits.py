from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
import yaml
from sgp4 import omm
from sgp4.api import Satrec
from skyfield.api import load
from skyfield.sgp4lib import EarthSatellite
from skyfield.toposlib import itrs

from planner import geometry, orbits
from planner.orbits import FleetError

ROOT = Path(__file__).resolve().parents[2]
FLEET_YAML = yaml.safe_load((ROOT / "fixtures" / "orbits" / "fleet.yaml").read_text("utf-8"))
N = len(FLEET_YAML)


@pytest.fixture(scope="module")
def fleet():
    return orbits.load_fixture_fleet()


@pytest.fixture(scope="module")
def eph(fleet):
    start = fleet.epoch_s
    return orbits.propagate(fleet, start, start + 86400.0, 60.0)


def test_load_fleet_keeps_yaml_order(fleet):
    assert len(fleet.sats) == N
    assert fleet.sats[0].sat_id == "SAT-01"
    assert [s.norad for s in fleet.sats] == [e["norad"] for e in FLEET_YAML]
    assert fleet.by_id("SAT-02").norad == FLEET_YAML[1]["norad"]
    assert fleet.sats[0].name
    assert fleet.source


def test_missing_norad_raises():
    csv_text = next((ROOT / "fixtures" / "orbits").glob("resource-*.csv")).read_text("utf-8")
    bad = [*FLEET_YAML, {"sat_id": "SAT-99", "norad": 1}]
    with pytest.raises(FleetError, match="1"):
        orbits.load_fleet(csv_text, bad, "test")


def test_ephemeris_shapes(eph):
    t = len(eph.times_s)
    assert t == 1441
    assert eph.teme_km.shape == (N, t, 3)
    assert eph.ecef_km.shape == (N, t, 3)
    assert eph.rev.shape == (N, t)
    assert np.issubdtype(eph.rev.dtype, np.integer)


def test_propagation_matches_skyfield(fleet, eph):
    ts = load.timescale(builtin=True)
    # Unix time ignores leap seconds, so go through the UTC calendar, not seconds since 1970.
    stamps = eph.times_s.astype("datetime64[s]").astype(object)
    t = ts.utc(
        [d.year for d in stamps],
        [d.month for d in stamps],
        [d.day for d in stamps],
        [d.hour for d in stamps],
        [d.minute for d in stamps],
        [d.second + (x % 1.0) for d, x in zip(stamps, eph.times_s, strict=True)],
    )
    for idx in (0, 13, N - 1):
        sat = Satrec()
        omm.initialize(sat, fleet.sats[idx].omm)
        ref = EarthSatellite.from_satrec(sat, ts).at(t).frame_xyz(itrs).km.T
        diff = np.linalg.norm(eph.ecef_km[idx] - ref, axis=1)
        assert diff.max() < 1.0


def test_revolutions_increase_about_15_per_day(eph):
    per_day = eph.rev[:, -1] - eph.rev[:, 0]
    assert ((per_day >= 14) & (per_day <= 16)).all()


def test_rev_increments_at_ascending_node(eph):
    z = eph.teme_km[0, :, 2]
    crossings = (z[:-1] < 0) & (z[1:] >= 0)
    assert np.array_equal(np.diff(eph.rev[0]) == 1, crossings)


def test_teme_to_ecef_preserves_norm_and_z():
    teme = np.array([[[7000.0, 0.0, 100.0], [0.0, 7000.0, -50.0]]])
    t = np.array([1.8e9, 1.8e9 + 3600.0])
    ecef = geometry.teme_to_ecef(teme, t)
    assert np.allclose(np.linalg.norm(ecef, axis=-1), np.linalg.norm(teme, axis=-1))
    assert np.allclose(ecef[..., 2], teme[..., 2])


def test_csv_parses_with_stdlib_reader():
    text = next((ROOT / "fixtures" / "orbits").glob("resource-*.csv")).read_text("utf-8")
    assert len(list(omm.parse_csv(io.StringIO(text)))) > N
