"""Fleet snapshot loading and vectorized SGP4 propagation."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import yaml
from sgp4 import omm
from sgp4.api import Satrec, SatrecArray

from planner import geometry
from planner.model import Ephemeris, Fleet, FleetSat

REPO_ROOT = Path(__file__).resolve().parents[1]
UNIX_JD = geometry.UNIX_JD


class FleetError(ValueError):
    """The fleet file names a satellite that the snapshot does not contain."""


class PropagationError(RuntimeError):
    """SGP4 reported an error for a satellite."""


def _epoch_s(text: str) -> float:
    epoch = datetime.fromisoformat(text)
    if epoch.tzinfo is None:
        epoch = epoch.replace(tzinfo=UTC)
    return epoch.timestamp()


def load_fleet(csv_text: str, fleet_yaml: list[dict], source: str) -> Fleet:
    by_norad = {int(rec["NORAD_CAT_ID"]): rec for rec in omm.parse_csv(io.StringIO(csv_text))}
    missing = [e["norad"] for e in fleet_yaml if int(e["norad"]) not in by_norad]
    if missing:
        raise FleetError(f"NORAD ids not in the snapshot: {', '.join(str(m) for m in missing)}")
    sats = []
    for entry in fleet_yaml:
        rec = by_norad[int(entry["norad"])]
        sats.append(
            FleetSat(
                sat_id=str(entry["sat_id"]),
                norad=int(entry["norad"]),
                name=rec["OBJECT_NAME"],
                omm=dict(rec),
            )
        )
    epoch_s = max(_epoch_s(s.omm["EPOCH"]) for s in sats)
    return Fleet(sats=tuple(sats), epoch_s=epoch_s, source=source)


def load_fixture_fleet() -> Fleet:
    folder = REPO_ROOT / "fixtures" / "orbits"
    csv_path = sorted(folder.glob("resource-*.csv"))[-1]
    fleet_yaml = yaml.safe_load((folder / "fleet.yaml").read_text(encoding="utf-8"))
    csv_text = csv_path.read_text(encoding="utf-8")
    return load_fleet(csv_text, fleet_yaml, f"CelesTrak GROUP=RESOURCE, {csv_path.name}")


def _satrec(sat: FleetSat) -> Satrec:
    rec = Satrec()
    omm.initialize(rec, sat.omm)
    return rec


def propagate(fleet: Fleet, start_s: float, end_s: float, step_s: float) -> Ephemeris:
    times_s = np.arange(start_s, end_s + step_s / 2.0, step_s, dtype=float)
    whole = np.floor(times_s / 86400.0)
    jd = UNIX_JD + whole
    fr = (times_s - whole * 86400.0) / 86400.0
    array = SatrecArray([_satrec(s) for s in fleet.sats])
    err, pos, _vel = array.sgp4(jd, fr)
    if err.any():
        bad = sorted({fleet.sats[i].sat_id for i in np.nonzero(err.any(axis=1))[0]})
        raise PropagationError(f"SGP4 failed for {', '.join(bad)}")
    teme = np.ascontiguousarray(pos)
    ecef = geometry.teme_to_ecef(teme, times_s)
    z = teme[:, :, 2]
    crossing = (z[:, :-1] < 0.0) & (z[:, 1:] >= 0.0)
    rev = np.zeros(z.shape, dtype=np.int64)
    rev[:, 1:] = np.cumsum(crossing, axis=1)
    return Ephemeris(times_s=times_s, teme_km=teme, ecef_km=ecef, rev=rev)


def satrec(sat: FleetSat) -> Satrec:
    """An SGP4 record for one satellite, for callers that propagate it many times."""
    return _satrec(sat)


def propagate_one(sat: FleetSat, times_s: np.ndarray, rec: Satrec | None = None) -> np.ndarray:
    """ECEF positions (T, 3) in km for one satellite at the given Unix times."""
    times_s = np.asarray(times_s, dtype=float)
    rec = rec if rec is not None else _satrec(sat)
    whole = np.floor(times_s / 86400.0)
    err, pos, _vel = rec.sgp4_array(UNIX_JD + whole, (times_s - whole * 86400.0) / 86400.0)
    if err.any():
        raise PropagationError(f"SGP4 failed for {sat.sat_id}")
    return geometry.teme_to_ecef(pos, times_s)
