"""Hypothesis strategies for small synthetic scheduling instances, shared by solver tests."""

from __future__ import annotations

import math

from hypothesis import strategies as st

from planner.conflicts import Placement
from planner.model import Opportunity, OrderSpec, SolveInput, Target
from planner.params import COLLECTION_S, FROZEN_WINDOW_S

SATS = ("SAT-01", "SAT-02", "SAT-03")
BASE_S = 1_800_000_000.0
REV_PERIOD_S = 5900.0
SPAN_S = 4 * 3600.0


def rev_of(start_s: float) -> int:
    return int((start_s - BASE_S) // REV_PERIOD_S)


_component = st.integers(min_value=-20, max_value=20)


def _normalise(v: tuple[int, int, int]) -> tuple[float, float, float]:
    norm = math.sqrt(sum(c * c for c in v))
    return (v[0] / norm, v[1] / norm, v[2] / norm)


def unit_vectors() -> st.SearchStrategy[tuple[float, float, float]]:
    """Random unit line-of-sight vectors on a coarse grid of directions."""
    return st.tuples(_component, _component, _component).filter(any).map(_normalise)


@st.composite
def opportunities_for(draw, order_id: str, n: int) -> list[Opportunity]:
    out = []
    for k in range(n):
        sat = draw(st.sampled_from(SATS))
        start = BASE_S + draw(st.floats(min_value=0.0, max_value=SPAN_S))
        out.append(
            Opportunity(
                id=f"{order_id}-o{k}",
                order_id=order_id,
                sat_id=sat,
                start_s=start,
                end_s=start + COLLECTION_S,
                off_nadir_deg=draw(st.floats(min_value=0.0, max_value=30.0)),
                los=draw(unit_vectors()),
                rev=rev_of(start),
            )
        )
    return out


@st.composite
def solve_inputs(draw, max_orders: int = 25, with_previous: bool = True) -> SolveInput:
    n_orders = draw(st.integers(min_value=1, max_value=max_orders))
    orders: list[OrderSpec] = []
    opps: dict[str, list[Opportunity]] = {}
    for i in range(n_orders):
        oid = f"ORD-{i:03d}"
        orders.append(
            OrderSpec(
                id=oid,
                name=f"Order {i}",
                target=Target(0.0, 0.0),
                window_start_s=BASE_S,
                window_end_s=BASE_S + SPAN_S,
                priority=draw(st.integers(min_value=1, max_value=5)),
            )
        )
        opps[oid] = draw(opportunities_for(oid, draw(st.integers(min_value=1, max_value=6))))

    now_s = BASE_S + draw(st.floats(min_value=0.0, max_value=SPAN_S))
    previous: dict[str, str] = {}
    frozen: set[str] = set()
    if with_previous and draw(st.booleans()):
        # A valid earlier placement: place a random subset one opportunity each, never in conflict.
        placement = Placement()
        for order in draw(st.permutations(orders)):
            if not draw(st.booleans()):
                continue
            choice = draw(st.sampled_from(opps[order.id]))
            if placement.can_place(choice):
                placement.place(choice)
                previous[order.id] = choice.id
                if choice.start_s < now_s + FROZEN_WINDOW_S:
                    frozen.add(order.id)
    return SolveInput(
        orders=orders, opportunities=opps, previous=previous, frozen=frozen, now_s=now_s
    )


@st.composite
def near_boundary_opportunities(draw, max_size: int = 30) -> list[Opportunity]:
    """Opportunities where many starts sit 0..150 s after an earlier start on the same satellite.

    Puts pairs close to the conflict cutoff so a sweep that stops too early is caught.
    """
    out: list[Opportunity] = []
    for k in range(draw(st.integers(min_value=0, max_value=max_size))):
        if out and draw(st.booleans()):
            base = draw(st.sampled_from(out))
            sat = base.sat_id
            start = base.start_s + draw(st.floats(min_value=0.0, max_value=150.0))
        else:
            sat = draw(st.sampled_from(SATS[:2]))
            start = BASE_S + draw(st.floats(min_value=0.0, max_value=SPAN_S))
        out.append(
            Opportunity(
                id=f"N-{k}",
                order_id=f"N{k}",
                sat_id=sat,
                start_s=start,
                end_s=start + COLLECTION_S,
                off_nadir_deg=0.0,
                los=draw(unit_vectors()),
                rev=rev_of(start),
            )
        )
    return out
