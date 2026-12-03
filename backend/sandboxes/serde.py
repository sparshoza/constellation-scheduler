"""JSON forms of the planner's orders, opportunities and pass records.

Every value is a plain JSON number, string or list, and Python writes floats in their shortest
round-tripping form, so a value read back is identical to the one written (access.as_of
compares start times exactly). Tuples come back as tuples.
"""

from __future__ import annotations

from planner.model import AccessDiagnostics, Opportunity, OrderSpec, PassRecord, Target


def order_to_json(o: OrderSpec) -> dict:
    return {
        "id": o.id,
        "name": o.name,
        "lat": o.target.lat_deg,
        "lon": o.target.lon_deg,
        "window_start_s": o.window_start_s,
        "window_end_s": o.window_end_s,
        "priority": o.priority,
        "max_off_nadir_deg": o.max_off_nadir_deg,
    }


def order_from_json(d: dict) -> OrderSpec:
    return OrderSpec(
        id=d["id"],
        name=d["name"],
        target=Target(float(d["lat"]), float(d["lon"])),
        window_start_s=float(d["window_start_s"]),
        window_end_s=float(d["window_end_s"]),
        priority=int(d["priority"]),
        max_off_nadir_deg=float(d["max_off_nadir_deg"]),
    )


def opportunity_to_json(o: Opportunity) -> dict:
    return {
        "id": o.id,
        "order_id": o.order_id,
        "sat_id": o.sat_id,
        "start_s": o.start_s,
        "end_s": o.end_s,
        "off_nadir_deg": o.off_nadir_deg,
        "los": list(o.los),
        "rev": o.rev,
    }


def opportunity_from_json(d: dict) -> Opportunity:
    x, y, z = (float(v) for v in d["los"])
    return Opportunity(
        id=d["id"],
        order_id=d["order_id"],
        sat_id=d["sat_id"],
        start_s=float(d["start_s"]),
        end_s=float(d["end_s"]),
        off_nadir_deg=float(d["off_nadir_deg"]),
        los=(x, y, z),
        rev=int(d["rev"]),
    )


def pass_to_json(p: PassRecord) -> dict:
    return {
        "sat_id": p.sat_id,
        "start_s": p.start_s,
        "end_s": p.end_s,
        "min_off_nadir_deg": p.min_off_nadir_deg,
        "candidate_starts": list(p.candidate_starts),
        "daylight_starts": list(p.daylight_starts),
    }


def pass_from_json(d: dict) -> PassRecord:
    return PassRecord(
        sat_id=d["sat_id"],
        start_s=float(d["start_s"]),
        end_s=float(d["end_s"]),
        min_off_nadir_deg=float(d["min_off_nadir_deg"]),
        candidate_starts=tuple(float(t) for t in d["candidate_starts"]),
        daylight_starts=tuple(float(t) for t in d["daylight_starts"]),
    )


def diagnostic_to_json(d: AccessDiagnostics) -> list[dict]:
    return [pass_to_json(p) for p in d.passes]


def diagnostic_from_json(items: list[dict]) -> AccessDiagnostics:
    return AccessDiagnostics(passes=tuple(pass_from_json(p) for p in items))


def orders_to_json(orders: list[OrderSpec]) -> list[dict]:
    return [order_to_json(o) for o in orders]


def orders_from_json(items: list[dict]) -> list[OrderSpec]:
    return [order_from_json(d) for d in items]


def opportunities_to_json(opps: dict[str, list[Opportunity]]) -> dict[str, list[dict]]:
    return {oid: [opportunity_to_json(o) for o in items] for oid, items in opps.items()}


def opportunities_from_json(data: dict[str, list[dict]]) -> dict[str, list[Opportunity]]:
    return {oid: [opportunity_from_json(d) for d in items] for oid, items in data.items()}


def diagnostics_to_json(diags: dict[str, AccessDiagnostics]) -> dict[str, list[dict]]:
    return {oid: diagnostic_to_json(d) for oid, d in diags.items()}


def diagnostics_from_json(data: dict[str, list[dict]]) -> dict[str, AccessDiagnostics]:
    return {oid: diagnostic_from_json(items) for oid, items in data.items()}
