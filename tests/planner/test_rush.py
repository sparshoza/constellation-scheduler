from __future__ import annotations

import time
from dataclasses import replace

import pytest

from planner import access, pipeline, rush
from planner.model import Assignment, OrderState, Target
from planner.params import (
    COLLECTION_S,
    FROZEN_WINDOW_S,
    HORIZON_H,
    RUSH_FREEZE_MARGIN_S,
    RUSH_LOOKAHEAD_H,
    RUSH_TARGETED_PAD_S,
)
from planner.scenario import REGIONS
from tests.planner import preset

HOUR = 3600.0


@pytest.fixture(scope="module", autouse=True)
def one_worker():
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SOLVER_WORKERS", "1")
        yield


def _carry(decisions) -> dict[str, OrderState]:
    return {
        oid: OrderState(oid, d.status, d.opportunity_id, d.reason) for oid, d in decisions.items()
    }


def _planned(now: float):
    _o, opps, diags = preset.preset()
    orders, states = preset.sandbox(now)
    out = pipeline.plan(orders, states, opps, diags, preset.fleet(), now)
    return orders, _carry(out.decisions), opps, diags, out


def _pick(now: float, planned):
    orders, states, opps, diags, out = planned
    return rush.pick_rush_order(
        states,
        opps,
        out.cpsat.assignments,
        preset.fleet(),
        preset.ephemeris(),
        now,
        orders=orders,
        diags=diags,
    )


def _a(start: float) -> Assignment:
    return Assignment("X", "X-0", "SAT-01", start, start + COLLECTION_S, 10.0)


def test_densest_cluster_and_second_one():
    lo, hi = 1000.0 * HOUR, 1012.0 * HOUR
    # Four collections within 30 min around lo + 5 h, two around lo + 9 h, one at lo + 1 h.
    starts = [lo + 5 * HOUR + k * 600.0 for k in range(4)] + [lo + 9 * HOUR, lo + 9.2 * HOUR]
    starts.append(lo + 1 * HOUR)
    windows = rush.cluster_windows(sorted(starts), lo, hi)
    assert len(windows) == 2
    (w0, w1), (v0, v1) = windows
    assert w1 - w0 == pytest.approx(2 * HOUR)
    assert all(w0 <= s and s + COLLECTION_S <= w1 for s in starts[:4])
    assert all(v0 <= s and s + COLLECTION_S <= v1 for s in starts[4:6])
    assert v1 <= w0 or v0 >= w1


def test_cluster_windows_stay_inside_range():
    lo, hi = 0.0, 12 * HOUR
    windows = rush.cluster_windows([lo + 60.0, lo + 120.0, hi - 100.0], lo, hi)
    for w0, w1 in windows:
        assert lo <= w0 < w1 <= hi
    assert rush.cluster_windows([], lo, hi) == []
    # Starts outside the range (frozen or past the lookahead) are ignored.
    assert rush.cluster_windows([lo - 10.0, hi + 10.0], lo, hi) == []


def test_region_membership_uses_great_circle_radius():
    la = REGIONS[0]
    assert rush.region_of(Target(la.lat_deg, la.lon_deg), REGIONS) == la
    # About 1 degree of latitude is 111 km: inside a 120 km radius, 2 degrees is outside.
    assert rush.region_of(Target(la.lat_deg + 1.0, la.lon_deg), REGIONS) == la
    assert rush.region_of(Target(la.lat_deg + 2.0, la.lon_deg), REGIONS) is None


def test_rush_order_shape():
    now = preset.ANCHOR_S + 8 * HOUR
    planned = _planned(now)
    order = _pick(now, planned)
    region = next(r for r in REGIONS if order.name == f"Rush order, {r.name}")
    assert order.id == "RUSH-1"
    assert order.priority == 5
    assert (order.target.lat_deg, order.target.lon_deg) == (region.lat_deg, region.lon_deg)
    assert now + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S <= order.window_start_s
    assert order.window_start_s < order.window_end_s
    assert order.window_end_s <= now + RUSH_LOOKAHEAD_H * HOUR
    assert order.window_end_s - order.window_start_s <= 2 * HOUR + 1e-6


def test_rush_id_counts_existing_rush_orders():
    now = preset.ANCHOR_S + 8 * HOUR
    orders, states, opps, diags, out = _planned(now)
    extra = [
        rush.pick_rush_order(
            states, opps, {}, preset.fleet(), preset.ephemeris(), now, orders=orders, diags=diags
        )
    ]
    assert extra[0].id == "RUSH-1"

    with_two = [*orders, replace(extra[0], id="RUSH-1"), replace(extra[0], id="RUSH-2")]
    picked = rush.pick_rush_order(
        states, opps, {}, preset.fleet(), preset.ephemeris(), now, orders=with_two, diags=diags
    )
    assert picked.id == "RUSH-3"
    # A gap (RUSH-1 deleted) does not reuse an id: next is one above the highest.
    gap = [*orders, replace(extra[0], id="RUSH-2")]
    picked = rush.pick_rush_order(
        states, opps, {}, preset.fleet(), preset.ephemeris(), now, orders=gap, diags=diags
    )
    assert picked.id == "RUSH-3"


def test_rush_without_assignments_still_returns_an_order(caplog):
    now = preset.ANCHOR_S + 8 * HOUR
    orders, states, opps, diags, _out = _planned(now)
    with caplog.at_level("WARNING", logger="planner.rush"):
        order = rush.pick_rush_order(
            states, opps, [], preset.fleet(), preset.ephemeris(), now, orders=orders, diags=diags
        )
    assert order.priority == 5
    assert "rush order" in caplog.text
    assert now + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S <= order.window_start_s
    assert order.window_start_s < order.window_end_s
    assert order.window_end_s <= now + RUSH_LOOKAHEAD_H * HOUR


def test_targeted_tier_displaces_when_region_windows_only_find_free_slots(monkeypatch):
    # At 03:00 every region-cluster candidate has a free slot (it would get YES); the targeted
    # tier aims at one scheduled collection and displaces it.
    now = preset.ANCHOR_S + 3 * HOUR
    planned = _planned(now)
    orders, _states, _opps, _diags, out = planned
    seen = []
    real = rush.dryrun.can_we_take

    def spy(cand, *args, **kwargs):
        answer = real(cand, *args, **kwargs)
        seen.append((cand, answer.verdict))
        return answer

    monkeypatch.setattr(rush.dryrun, "can_we_take", spy)
    order = _pick(now, planned)

    assert len(seen) <= 12
    picked = [v for c, v in seen if c == order]
    assert picked and picked[-1] == "YES_WITH_MOVES"
    earlier = [v for c, v in seen[: seen.index((order, picked[-1]))]]
    assert "YES_WITH_MOVES" not in earlier
    centres = {Target(r.lat_deg, r.lon_deg) for r in REGIONS}
    assert order.target not in centres
    by_id = {o.id: o for o in orders}
    hit = [
        a
        for a in out.cpsat.assignments.values()
        if by_id[a.order_id].target == order.target
        and order.window_start_s <= a.start_s
        and a.end_s <= order.window_end_s
    ]
    assert hit, "the targeted candidate covers a scheduled collection at its order's target"
    assert order.window_end_s - order.window_start_s <= 2 * RUSH_TARGETED_PAD_S + COLLECTION_S
    assert order.window_start_s >= now + FROZEN_WINDOW_S + RUSH_FREEZE_MARGIN_S
    assert order.priority == 5 and order.id == "RUSH-1"
    assert order.name.startswith("Rush order, ")


def test_targeted_tier_skips_collections_with_a_free_neighbour_slot(monkeypatch):
    # At 00:00 the first targeted collections (Rotterdam, Nairobi) each keep a free slot in the
    # same pass, so a dry run would say YES. Only candidates whose every slot is taken are
    # confirmed, and one of them displaces work.
    now = preset.ANCHOR_S
    planned = _planned(now)
    seen = []
    real = rush.dryrun.can_we_take

    def spy(cand, *args, **kwargs):
        answer = real(cand, *args, **kwargs)
        seen.append((cand, answer.verdict))
        return answer

    monkeypatch.setattr(rush.dryrun, "can_we_take", spy)
    t0 = time.perf_counter()
    order = _pick(now, planned)
    elapsed = time.perf_counter() - t0
    assert len(seen) <= 12
    assert seen[-1] == (order, "YES_WITH_MOVES")
    centres = {Target(r.lat_deg, r.lon_deg) for r in REGIONS}
    targeted = [c for c, _v in seen if c.target not in centres]
    assert targeted and all(v != "YES" for c, v in seen if c in targeted)
    print(f"pick_rush_order at 00:00: {elapsed:.1f} s, {len(seen)} dry runs")


def test_only_fully_blocked_candidates_are_dry_run(monkeypatch):
    # Region-cluster candidates with a free slot are skipped without a solve: at 00:00 every
    # one of them has a free slot, so every dry run is of a candidate whose slots are all taken.
    now = preset.ANCHOR_S
    planned = _planned(now)
    seen = []
    real = rush.dryrun.can_we_take

    def spy(cand, *args, **kwargs):
        answer = real(cand, *args, **kwargs)
        seen.append(answer.verdict)
        return answer

    monkeypatch.setattr(rush.dryrun, "can_we_take", spy)
    _pick(now, planned)
    assert seen and "YES" not in seen
    assert len(seen) <= 12


def test_free_candidate_is_taken_without_a_solve_when_nothing_displaces(monkeypatch):
    # If no dry run displaces work, the first candidate with a free slot is returned.
    now = preset.ANCHOR_S
    planned = _planned(now)
    real = rush.dryrun.can_we_take

    def never_moves(cand, *args, **kwargs):
        answer = real(cand, *args, **kwargs)
        return replace(answer, verdict="NO")

    monkeypatch.setattr(rush.dryrun, "can_we_take", never_moves)
    order = _pick(now, planned)
    centres = {Target(r.lat_deg, r.lon_deg) for r in REGIONS}
    assert order.target in centres  # tier one comes first among free candidates


def test_horizon_end_is_passed_to_every_check(monkeypatch):
    now = preset.ANCHOR_S + 8 * HOUR
    orders, states, opps, diags, out = _planned(now)
    end = now + 24 * HOUR
    seen_dry, seen_access = [], []
    real_dry, real_access = rush.dryrun.can_we_take, rush.access.order_access

    def dry(*args, **kwargs):
        seen_dry.append(kwargs.get("horizon_end_s"))
        return real_dry(*args, **kwargs)

    def acc(order, fleet, eph, horizon):
        seen_access.append(horizon[1])
        return real_access(order, fleet, eph, horizon)

    monkeypatch.setattr(rush.dryrun, "can_we_take", dry)
    monkeypatch.setattr(rush.access, "order_access", acc)
    rush.pick_rush_order(
        states,
        opps,
        out.cpsat.assignments,
        preset.fleet(),
        preset.ephemeris(),
        now,
        orders=orders,
        diags=diags,
        horizon_end_s=end,
    )
    assert seen_dry and set(seen_dry) == {end}
    assert seen_access and set(seen_access) == {end}


@pytest.mark.slow
def test_rush_bumps_something_every_hour():
    fleet, eph = preset.fleet(), preset.ephemeris()
    _o, opps, diags = preset.preset()
    failures = []
    t0 = time.perf_counter()
    for hour in range(24):
        now = preset.ANCHOR_S + hour * HOUR
        orders, states, _opps, _diags, first = _planned(now)
        order = _pick(now, (orders, states, opps, diags, first))
        r_opps, r_diag = access.order_access(order, fleet, eph, (now, now + HORIZON_H * HOUR))
        states2 = {**states, order.id: OrderState(order.id, "SUBMITTED", None, None)}
        second = pipeline.plan(
            [*orders, order],
            states2,
            {**opps, order.id: r_opps},
            {**diags, order.id: r_diag},
            fleet,
            now,
        )
        mine = second.decisions[order.id]
        displaced = [
            oid
            for oid, d in second.decisions.items()
            if oid != order.id
            and d.changed
            and (d.status == "MOVED" or (d.status == "REJECTED" and d.reason.code == "BUMPED"))
        ]
        print(f"hour {hour:02d}: {order.name}, {mine.status}, displaced {displaced}")
        if mine.status != "SCHEDULED" or not displaced:
            failures.append((hour, order.name, mine.status, mine.reason.code, displaced))
    print(f"24 hours in {time.perf_counter() - t0:.0f} s")
    assert failures == []
