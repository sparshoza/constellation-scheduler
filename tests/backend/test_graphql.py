"""GraphQL API over the sandbox services (spec section 8).

Requests go through Django's test client against /graphql. The clock is injected by patching
backend.gql.context.utcnow, so every request sees a time the test chose.
"""

from __future__ import annotations

import json
import re
import statistics
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
import strawberry
from strawberry.extensions import QueryDepthLimiter

from backend.gql import context as gql_context
from backend.gql import schema as gql_schema
from backend.sandboxes import services
from backend.sandboxes.models import Order, OrderEvent, Plan, Sandbox
from planner.params import HORIZON_H, MIN_RUN_INTERVAL_S
from tests.backend.conftest import NOW

REPO = Path(__file__).resolve().parents[2]
RUN_GAP = timedelta(seconds=MIN_RUN_INTERVAL_S)

ORDER_FIELDS = """
  id name lat lon windowStart windowEnd priority maxOffNadir status
  reason { code text facts }
"""

SUBMIT = (
    """
mutation Submit($key: String!, $input: OrderInput!) {
  submitOrder(key: $key, input: $input) {
    __typename
    ... on Order { """
    + ORDER_FIELDS
    + """ }
    ... on IdempotencyConflict { key orderId }
    ... on ValidationError { field message }
    ... on SandboxFull { limit }
  }
}
"""
)

RUN = """
mutation { runSchedule {
  __typename
  ... on Plan { solver status value solveMs summary assignments { orderId satId start end } }
  ... on RateLimited { retryAfterSeconds }
} }
"""


START = "query StartSession { sandbox { id expiresAt createdFresh } }"


class Clock:
    def __init__(self):
        self.now = NOW

    def advance(self, delta: timedelta) -> None:
        self.now += delta


@pytest.fixture
def clock(monkeypatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(gql_context, "utcnow", lambda: clock.now)
    return clock


class Api:
    def __init__(self, client, clock: Clock):
        self.client = client
        self.clock = clock
        self.sandbox_id: str | None = None
        self.last = None

    def start(self) -> str:
        """Start a session the way the web app does: ask for the sandbox, keep its id."""
        self.post(START)
        assert self.sandbox_id
        return self.sandbox_id

    def post(
        self,
        query: str,
        variables: dict | None = None,
        sandbox_id: str | None = None,
        start: bool = True,
    ):
        asks_for_sandbox = re.search(r"\bsandbox\s*\{", query) is not None
        if start and sandbox_id is None and self.sandbox_id is None and not asks_for_sandbox:
            self.start()
        headers = {}
        sid = sandbox_id or self.sandbox_id
        if sid:
            headers["HTTP_X_SANDBOX_ID"] = sid
        response = self.client.post(
            "/graphql",
            data=json.dumps({"query": query, "variables": variables or {}}),
            content_type="application/json",
            **headers,
        )
        self.last = response
        body = response.json()
        if "X-Sandbox-Id" in response.headers:
            self.sandbox_id = response.headers["X-Sandbox-Id"]
        return body

    def data(self, query: str, variables: dict | None = None):
        body = self.post(query, variables)
        assert "errors" not in body, body
        return body["data"]


@pytest.fixture
def api(preset, one_worker, clock, client) -> Api:
    return Api(client, clock)


def order_input(**changes) -> dict:
    base = {
        "name": "Harbour check",
        "lat": 34.0,
        "lon": -118.2,
        "windowStart": (NOW + timedelta(hours=2)).isoformat(),
        "windowEnd": (NOW + timedelta(hours=26)).isoformat(),
        "priority": 3,
        "maxOffNadir": 30.0,
    }
    return {**base, **changes}


def submit(api: Api, key: str, **changes) -> dict:
    return api.data(SUBMIT, {"key": key, "input": order_input(**changes)})["submitOrder"]


@pytest.mark.django_db
def test_new_sandbox_header(api):
    query = "{ sandbox { id expiresAt createdFresh } }"
    first = api.data(query)["sandbox"]
    assert first["createdFresh"] is True
    assert api.last.headers["X-Sandbox-Id"] == first["id"]
    assert api.last.headers["X-Sandbox-Created"] == "1"

    api.clock.advance(timedelta(minutes=5))
    again = api.data(query)["sandbox"]
    assert again["id"] == first["id"] and again["createdFresh"] is False
    assert api.last.headers["X-Sandbox-Id"] == first["id"]
    assert "X-Sandbox-Created" not in api.last.headers
    assert again["expiresAt"] > first["expiresAt"]

    # An unknown or expired id quietly gets a fresh sandbox, announced by the headers.
    api.clock.advance(timedelta(hours=7))
    fresh = api.data(query)["sandbox"]
    assert fresh["id"] != first["id"] and fresh["createdFresh"] is True
    assert api.last.headers["X-Sandbox-Created"] == "1"
    assert Sandbox.objects.filter(id=fresh["id"]).exists()


@pytest.mark.django_db
def test_headers_are_not_needed_for_introspection(api):
    body = api.post("{ __schema { queryType { name } } }", start=False)
    assert body["data"]["__schema"]["queryType"]["name"] == "Query"
    assert Sandbox.objects.count() == 0


@pytest.mark.django_db
def test_submit_then_schedule_then_reasons(api):
    placed = submit(api, "k-1")
    assert placed["__typename"] == "Order"
    assert placed["status"] == "SUBMITTED" and placed["reason"] is None
    new_id = placed["id"]
    assert new_id.startswith("ORD-")

    ran = api.data(RUN)["runSchedule"]
    assert ran["__typename"] == "Plan" and ran["solver"] == "CPSAT"
    assert ran["assignments"] and ran["value"] > 0
    assert "SAT-" in ran["assignments"][0]["satId"]

    orders = api.data("{ orders { " + ORDER_FIELDS + " } }")["orders"]
    assert len(orders) > 100
    assert all(o["reason"] and o["reason"]["text"] for o in orders)
    assert {o["status"] for o in orders} <= {"SCHEDULED", "MOVED", "REJECTED", "SUBMITTED"}
    waiting = [o for o in orders if o["status"] == "SUBMITTED"]
    assert all(o["reason"]["code"] == "PAST_HORIZON" for o in waiting)
    scheduled = api.data("{ orders(status: SCHEDULED) { id status } }")["orders"]
    assert scheduled and {o["status"] for o in scheduled} == {"SCHEDULED"}

    detail = api.data(
        """query($id: String!) { order(id: $id) {
          id status reason { code text facts }
          opportunities { id satId start end offNadirDeg }
          events { fromStatus toStatus reasonCode at }
        } }""",
        {"id": scheduled[0]["id"]},
    )["order"]
    assert detail["reason"]["text"] and isinstance(detail["reason"]["facts"], dict)
    assert detail["opportunities"] and detail["events"][0]["toStatus"] == "SCHEDULED"
    assert api.data('query { order(id: "NOPE-1") { id } }')["order"] is None

    plan = api.data(
        """{ plan { solver status value objective bestBound solveMs summary
        assignments { orderId satId start end offNadirDeg } } }"""
    )["plan"]
    assert plan["solver"] == "CPSAT" and plan["value"] == ran["value"]
    assert len(plan["assignments"]) == len(ran["assignments"])

    both = api.data(
        "{ compare { cpsat { value scheduledCount solveMs status } "
        "greedy { value scheduledCount solveMs status } } }"
    )["compare"]
    assert both["cpsat"]["scheduledCount"] == len(plan["assignments"])
    assert both["cpsat"]["value"] >= both["greedy"]["value"] > 0


@pytest.mark.django_db
def test_empty_sandbox_has_no_plan_or_comparison(api):
    data = api.data("{ plan { id } compare { cpsat { value } greedy { value } } }")
    assert data["plan"] is None and data["compare"] is None


@pytest.mark.django_db
def test_idempotent_submit_over_graphql(api):
    first = submit(api, "same-key")
    count = Order.objects.count()
    replay = submit(api, "same-key")
    assert replay == first and Order.objects.count() == count

    conflict = submit(api, "same-key", priority=5)
    assert conflict["__typename"] == "IdempotencyConflict"
    assert conflict["key"] == "same-key" and conflict["orderId"] == first["id"]
    assert Order.objects.count() == count


@pytest.mark.django_db
def test_submit_orders_batch(api):
    result = api.data(
        """mutation($items: [KeyedOrderInput!]!) { submitOrders(items: $items) {
          __typename ... on Order { id } ... on ValidationError { field } } }""",
        {
            "items": [
                {"key": "b-1", "input": order_input()},
                {"key": "b-2", "input": order_input(lat=95)},
                {"key": "b-1", "input": order_input()},
            ]
        },
    )["submitOrders"]
    assert [r["__typename"] for r in result] == ["Order", "ValidationError", "Order"]
    assert result[1]["field"] == "lat" and result[0]["id"] == result[2]["id"]


@pytest.mark.django_db
def test_submit_orders_batch_is_capped(api):
    body = api.post(
        "mutation($items: [KeyedOrderInput!]!) { submitOrders(items: $items) { __typename } }",
        {"items": [{"key": f"k{i}", "input": order_input()} for i in range(51)]},
    )
    assert body["errors"] and "at most" in body["errors"][0]["message"]


CASES = [
    ("name", {"name": "   "}),
    ("lat", {"lat": 90.5}),
    ("lat", {"lat": -91}),
    ("lon", {"lon": 180.5}),
    ("lon", {"lon": -181}),
    (
        "windowEnd",
        {"windowEnd": (NOW + timedelta(hours=1)).isoformat()},  # before the start
    ),
    (
        "windowEnd",
        {  # entirely in the past
            "windowStart": (NOW - timedelta(hours=5)).isoformat(),
            "windowEnd": (NOW - timedelta(hours=1)).isoformat(),
        },
    ),
    (
        "windowStart",
        {  # past the horizon
            "windowStart": (NOW + timedelta(hours=HORIZON_H + 1)).isoformat(),
            "windowEnd": (NOW + timedelta(hours=HORIZON_H + 5)).isoformat(),
        },
    ),
    ("windowStart", {"windowStart": "2026-12-04T08:00:00"}),  # no time zone
    ("priority", {"priority": 0}),
    ("priority", {"priority": 6}),
    ("maxOffNadir", {"maxOffNadir": 0}),
    ("maxOffNadir", {"maxOffNadir": 61}),
]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("field", "changes"), CASES, ids=[f"{f}-{i}" for i, (f, _) in enumerate(CASES)]
)
def test_validation_error_union(api, field, changes):
    submit(api, "seed")  # creates the sandbox and one stored order
    before = Order.objects.count()
    result = submit(api, "bad", **changes)
    assert result["__typename"] == "ValidationError"
    assert result["field"] == field and result["message"]
    assert Order.objects.count() == before
    assert not Order.objects.filter(key="bad").exists()


@pytest.mark.django_db
def test_validation_error_for_key(api):
    result = api.data(SUBMIT, {"key": "", "input": order_input()})["submitOrder"]
    assert result["__typename"] == "ValidationError" and result["field"] == "key"


@pytest.mark.django_db
def test_sandbox_full_union(api, monkeypatch):
    monkeypatch.setattr(services, "MAX_ORDERS_PER_SANDBOX", 1)
    result = submit(api, "one-too-many")
    assert result["__typename"] == "SandboxFull" and result["limit"] == 1


@pytest.mark.django_db
def test_rate_limited_union(api):
    first = api.data(RUN)["runSchedule"]
    assert first["__typename"] == "Plan"
    api.clock.advance(timedelta(seconds=0.5))
    second = api.data(RUN)["runSchedule"]
    assert second["__typename"] == "RateLimited"
    assert 0 < second["retryAfterSeconds"] <= MIN_RUN_INTERVAL_S
    assert Plan.objects.filter(solver="CPSAT").count() == 1
    api.clock.advance(RUN_GAP)
    assert api.data(RUN)["runSchedule"]["__typename"] == "Plan"


RUSH = (
    "mutation { addRushOrder { __typename ... on Order { id priority status } "
    "... on ValidationError { field message } } }"
)


@pytest.mark.django_db
def test_rush_order_after_schedule(api):
    api.data(RUN)
    api.clock.advance(RUN_GAP)
    rush = api.data(RUSH)["addRushOrder"]
    assert rush["__typename"] == "Order" and rush["id"] == "RUSH-1"
    assert rush["priority"] == 5 and rush["status"] == "SUBMITTED"


@pytest.mark.django_db
def test_rush_validation_maps_to_rush_field(api, monkeypatch):
    def too_late(sb, now):
        raise services.ValidationError("window_start", "The window must start before 2026-12-08.")

    monkeypatch.setattr(services, "add_rush_order", too_late)
    result = api.data(RUSH)["addRushOrder"]
    assert result["__typename"] == "ValidationError" and result["field"] == "rush"
    assert result["message"] == (
        "No rush window fits before this scenario ends. Reset the sandbox to load a fresh day."
    )
    assert "2026" not in result["message"]


@pytest.mark.django_db
def test_rush_near_end_of_scenario(api):
    api.clock.now = NOW.replace(hour=0, minute=0) + timedelta(hours=95, minutes=59)
    result = api.data(RUSH)["addRushOrder"]
    assert result["__typename"] in ("Order", "ValidationError")
    if result["__typename"] == "ValidationError":
        assert result["field"] == "rush"


@pytest.mark.django_db
def test_reset_sandbox(api):
    submit(api, "mine")
    sid = api.data("{ sandbox { id } }")["sandbox"]["id"]
    reset = api.data("mutation { resetSandbox { id createdFresh } }")["resetSandbox"]
    assert reset["id"] == sid
    assert reset["createdFresh"] is True  # the reset made it afresh
    assert not Order.objects.filter(key="mine").exists()
    assert Order.objects.filter(sandbox_id=sid).exists()


CAN = """query($input: OrderInput!) { canWeTake(input: $input) {
  verdict moved bumped reason { code text facts }
  assignment { satId start end offNadirDeg }
} }"""


@pytest.mark.django_db
def test_can_we_take_does_not_persist(api):
    api.data(RUN)
    api.clock.advance(RUN_GAP)
    counts = (Order.objects.count(), Plan.objects.count(), OrderEvent.objects.count())
    answer = api.data(CAN, {"input": order_input(priority=5)})["canWeTake"]
    assert answer["verdict"] in ("YES", "YES_WITH_MOVES", "NO")
    assert answer["reason"]["text"]
    if answer["verdict"] != "NO":
        assert answer["assignment"]["satId"].startswith("SAT-")
    assert (Order.objects.count(), Plan.objects.count(), OrderEvent.objects.count()) == counts

    body = api.post(CAN, {"input": order_input(priority=9)})
    assert body["errors"][0]["extensions"] == {"code": "VALIDATION", "field": "priority"}
    assert (Order.objects.count(), Plan.objects.count(), OrderEvent.objects.count()) == counts


@pytest.mark.django_db
def test_ground_track_shape(api):
    start = NOW
    query = """query($from: DateTime!, $to: DateTime!) {
      groundTracks(satIds: ["SAT-01", "SAT-02"], fromTime: $from, toTime: $to, stepSeconds: 60) {
        satId points { t lat lon } } }"""
    tracks = api.data(
        query, {"from": start.isoformat(), "to": (start + timedelta(minutes=10)).isoformat()}
    )["groundTracks"]
    assert [t["satId"] for t in tracks] == ["SAT-01", "SAT-02"]
    for track in tracks:
        assert len(track["points"]) == 11
        for p in track["points"]:
            assert start.timestamp() <= p["t"] <= start.timestamp() + 600
            assert -90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180

    bad = api.post(
        'query { groundTracks(satIds: ["SAT-99"], fromTime: "2026-12-04T06:00:00+00:00", '
        'toTime: "2026-12-04T07:00:00+00:00") { satId } }'
    )
    assert "unknown satellite" in bad["errors"][0]["message"]


@pytest.mark.django_db
def test_ground_tracks_use_the_request_sandbox(api, monkeypatch):
    seen = {}
    real = services.ground_tracks

    def spy(sat_ids, from_s, to_s, step_s, sb=None):
        seen["sb"] = sb
        return real(sat_ids, from_s, to_s, step_s, sb=sb)

    monkeypatch.setattr(services, "ground_tracks", spy)
    api.data(
        'query { groundTracks(satIds: ["SAT-01"], fromTime: "2026-12-04T06:00:00+00:00", '
        'toTime: "2026-12-04T06:05:00+00:00") { satId } }'
    )
    assert seen["sb"] is not None and str(seen["sb"].id) == api.sandbox_id


@pytest.mark.django_db
def test_fleet_and_snapshot_describe_the_sandbox_snapshot(api, preset):
    fleet = api.data("{ fleet { satId orbitName norad epoch } }")["fleet"]
    assert len(fleet) >= 30
    assert fleet[0]["satId"] == "SAT-01" and fleet[0]["orbitName"] and fleet[0]["norad"] > 0
    snap = api.data("{ orbitSnapshot { source fetchedAt epochMin epochMax } }")["orbitSnapshot"]
    assert snap["source"] == preset.snapshot.source
    assert snap["epochMax"].startswith(f"{preset.snapshot.epoch_max:%Y-%m-%dT%H:%M}")


@pytest.mark.django_db
def test_newer_snapshot_does_not_leak_into_a_sandbox(api, preset):
    from backend.fleet.models import OrbitSnapshot

    api.data("{ sandbox { id } }")
    newer = OrbitSnapshot.objects.create(
        fetched_at=preset.snapshot.fetched_at + timedelta(days=1),
        source=OrbitSnapshot.SOURCE_CELESTRAK,
        csv_text="not a real snapshot",
        epoch_min=preset.snapshot.epoch_min + timedelta(days=1),
        epoch_max=preset.snapshot.epoch_max + timedelta(days=1),
        is_good=True,
    )
    snap = api.data("{ orbitSnapshot { source epochMax } }")["orbitSnapshot"]
    assert snap["source"] == preset.snapshot.source != newer.source
    assert len(api.data("{ fleet { satId } }")["fleet"]) >= 30


@pytest.mark.django_db
def test_capacity(api):
    api.data(RUN)
    buckets = api.data("{ capacity(bucketHours: 12) { satId start end planned limit } }")[
        "capacity"
    ]
    assert len(buckets) % (HORIZON_H // 12) == 0
    assert sum(b["planned"] for b in buckets) > 0
    default = api.data("{ capacity { satId } }")["capacity"]
    assert len(default) == len(buckets) * 2
    bad = api.post("{ capacity(bucketHours: 0) { satId } }")
    assert bad["errors"][0]["extensions"]["field"] == "bucketHours"


@pytest.mark.django_db
def test_unexpected_errors_become_graphql_errors(api, monkeypatch, caplog):
    def boom(sb, now):
        raise RuntimeError("database fell over")

    monkeypatch.setattr(services, "run_schedule", boom)
    body = api.post(RUN)
    assert body["errors"] and body["data"] is None
    assert "database fell over" not in json.dumps(body)
    assert any("database fell over" in r.getMessage() or r.exc_info for r in caplog.records)


def test_schema_file_current():
    result = subprocess.run(
        [sys.executable, "scripts/export_schema.py", "--print"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**__import__("os").environ, "PYTHONPATH": str(REPO)},
    )
    assert result.returncode == 0, result.stderr
    on_disk = (REPO / "schema.graphql").read_bytes().decode("utf-8")
    assert "\r" not in on_disk
    assert on_disk == result.stdout.replace("\r\n", "\n")


@pytest.mark.slow
@pytest.mark.django_db
def test_warm_queries_fast(api, capsys):
    api.data(RUN)
    count = Order.objects.count()
    assert count >= 150
    orders_q = "{ orders { " + ORDER_FIELDS + " } }"
    plan_q = (
        "{ plan { solver status value objective bestBound solveMs summary "
        "assignments { orderId satId start end offNadirDeg } } }"
    )
    timings = {}
    for name, query in (("orders", orders_q), ("plan", plan_q)):
        api.data(query)  # warm
        samples = []
        for _ in range(5):
            started = time.perf_counter()
            api.data(query)
            samples.append((time.perf_counter() - started) * 1000.0)
        timings[name] = statistics.median(samples)
    with capsys.disabled():
        print(f"\nwarm GraphQL ({count} orders), median of 5, ms: {timings}")
    assert timings["orders"] < 200 and timings["plan"] < 200, timings


# Cost limits on the public endpoint ----------------------------------------------------------


def _codes(body: dict) -> list[str]:
    return [e.get("extensions", {}).get("code", "") for e in body.get("errors", [])]


def _messages(body: dict) -> str:
    return " ".join(e["message"] for e in body.get("errors", []))


@pytest.mark.django_db
def test_header_less_request_only_starts_a_session_by_asking_for_the_sandbox(api):
    body = api.post("{ orders { id } }", start=False)
    assert "NO_SANDBOX" in _codes(body), body
    assert "X-Sandbox-Id" not in api.last.headers
    assert Sandbox.objects.count() == 0
    body = api.post("mutation { runSchedule { __typename } }", start=False)
    assert "NO_SANDBOX" in _codes(body)
    assert Sandbox.objects.count() == 0 and Plan.objects.count() == 0

    sid = api.start()
    assert api.last.headers["X-Sandbox-Created"] == "1"
    assert Sandbox.objects.filter(id=sid).count() == 1
    assert api.data("{ orders { id } }")["orders"]


@pytest.mark.django_db
def test_unknown_id_still_gets_a_fresh_sandbox(api):
    body = api.post("{ orders { id } }", sandbox_id="00000000-0000-4000-8000-000000000000")
    assert "errors" not in body
    assert api.last.headers["X-Sandbox-Created"] == "1"


@pytest.mark.django_db
def test_aliases_are_limited(api):
    api.start()
    many = "{ " + " ".join(f"a{k}: fleet {{ satId }}" for k in range(3)) + " }"
    body = api.post(many)
    assert body.get("data") is None
    assert "aliases" in _messages(body).lower()


@strawberry.type
class DepthNode:
    @strawberry.field
    def child(self) -> DepthNode:
        return DepthNode()


@strawberry.type
class DepthQuery:
    @strawberry.field
    def node(self) -> DepthNode:
        return DepthNode()


def test_depth_is_limited():
    # The schema nests two levels at most today, so the limit is shown on a recursive type.
    assert any(isinstance(e, QueryDepthLimiter) for e in gql_schema.schema.extensions)
    limited = strawberry.Schema(DepthQuery, extensions=[QueryDepthLimiter(gql_schema.MAX_DEPTH)])
    nested = "{ node { __typename } }"
    for _ in range(gql_schema.MAX_DEPTH - 1):
        nested = nested.replace("__typename", "child { __typename }")
    assert limited.execute_sync(nested).errors is None
    deeper = limited.execute_sync(nested.replace("__typename", "child { __typename }"))
    assert deeper.errors and "depth" in deeper.errors[0].message


@pytest.mark.django_db
def test_tokens_are_limited(api):
    api.start()
    big = "{ fleet { " + "satId " * 500 + "} }"
    body = api.post(big)
    assert body.get("data") is None
    assert "token" in _messages(body).lower()


TWO_SOLVES = [
    "mutation { runSchedule { __typename } addRushOrder { __typename } }",
    "mutation { a: runSchedule { __typename } b: runSchedule { __typename } }",
    "mutation { ...M } fragment M on Mutation { runSchedule { __typename } resetSandbox { id } }",
    "query Q($i: OrderInput!) { canWeTake(input: $i) { verdict } "
    "... on Query { b: canWeTake(input: $i) { verdict } } }",
]


@pytest.mark.django_db
@pytest.mark.parametrize("query", TWO_SOLVES)
def test_one_costly_field_per_operation(api, query):
    api.start()
    orders_before = Order.objects.count()
    body = api.post(query, {"i": order_input()} if "$i" in query else None)
    assert body.get("data") is None, body
    assert "TOO_COSTLY" in _codes(body), body
    assert "at most one" in _messages(body)
    assert Plan.objects.count() == 0 and Order.objects.count() == orders_before


@pytest.mark.django_db
def test_queries_over_get_are_refused(api):
    api.start()
    response = api.client.get(
        "/graphql", {"query": "{ orders { id } }"}, HTTP_X_SANDBOX_ID=api.sandbox_id
    )
    assert response.status_code in (400, 405)
    assert b"orders" not in response.content or b"errors" in response.content


def _web_operations() -> dict[str, str]:
    """Each operation in the web app's queries.graphql with the fragments it uses."""
    from graphql import FragmentDefinitionNode, OperationDefinitionNode, parse, print_ast
    from graphql.language import Visitor, visit

    doc = parse((REPO / "web" / "src" / "api" / "queries.graphql").read_text(encoding="utf-8"))
    frags = {d.name.value: d for d in doc.definitions if isinstance(d, FragmentDefinitionNode)}

    def used(node, acc: set[str]) -> set[str]:
        class Spreads(Visitor):
            def enter_fragment_spread(self, n, *_args):
                if n.name.value not in acc:
                    acc.add(n.name.value)
                    used(frags[n.name.value], acc)

        visit(node, Spreads())
        return acc

    out = {}
    for op in doc.definitions:
        if isinstance(op, OperationDefinitionNode):
            parts = [print_ast(op), *(print_ast(frags[n]) for n in sorted(used(op, set())))]
            out[op.name.value] = "\n".join(parts)
    return out


@pytest.mark.django_db
def test_every_web_operation_passes_the_limits(api):
    ops = _web_operations()
    assert {"StartSession", "Shell", "RunSchedule", "CanWeTake"} <= set(ops)
    start = api.post(ops["StartSession"], start=False)
    assert "errors" not in start and api.sandbox_id
    later = (NOW + timedelta(hours=1)).isoformat()
    variables = {
        "Orders": {"status": None},
        "OrderDetail": {"id": "ORD-0001"},
        "Capacity": {"bucketHours": 6},
        "GroundTracks": {
            "satIds": ["SAT-01"],
            "fromTime": NOW.isoformat(),
            "toTime": later,
            "stepSeconds": 60,
        },
        "CanWeTake": {"input": order_input()},
        "SubmitOrder": {"key": "web-op", "input": order_input()},
    }
    order = [n for n in ops if n not in ("StartSession", "RunSchedule", "ResetSandbox")]
    for name in [*order, "RunSchedule", "ResetSandbox"]:
        if name == "RunSchedule":
            api.clock.advance(RUN_GAP)
        body = api.post(ops[name], variables.get(name))
        assert "errors" not in body, (name, body)
