import math
from collections import Counter

from planner.params import PRESET_ORDER_COUNT, PRESET_SPAN_H
from planner.scenario import REGIONS, generate_orders, preset_orders

ANCHOR = 1_796_256_000.0  # 2026-12-03 00:00 UTC
EARTH_KM = 6371.0


def _km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return EARTH_KM * math.acos(max(-1.0, min(1.0, c)))


def test_deterministic():
    a = generate_orders(42, 120, ANCHOR, 96.0)
    b = generate_orders(42, 120, ANCHOR, 96.0)
    c = generate_orders(43, 120, ANCHOR, 96.0)
    assert a == b
    assert a != c
    assert preset_orders(ANCHOR) == preset_orders(ANCHOR)
    assert len(preset_orders(ANCHOR)) == PRESET_ORDER_COUNT


def test_counts_and_ranges():
    span_h = 96.0
    orders = generate_orders(7, 300, ANCHOR, span_h)
    assert len(orders) == 300
    assert [o.id for o in orders[:2]] == ["ORD-0001", "ORD-0002"]
    assert orders[-1].id == "ORD-0300"
    end = ANCHOR + span_h * 3600
    for o in orders:
        assert -90 <= o.target.lat_deg <= 90
        assert -180 <= o.target.lon_deg <= 180
        assert ANCHOR <= o.window_start_s < o.window_end_s <= end
        length = o.window_end_s - o.window_start_s
        assert length <= 48 * 3600 + 1e-6
        assert length >= 6 * 3600 - 1e-6 or o.window_end_s == end
        assert o.priority in (1, 2, 3, 4, 5)
        assert o.max_off_nadir_deg in (20.0, 25.0, 30.0, 35.0, 40.0)
        assert o.name


def test_clustered():
    orders = generate_orders(11, 1000, ANCHOR, 96.0)
    by_city = {r.name: r for r in REGIONS}
    inside = 0
    clustered = 0
    max_dist = {}
    counts = Counter()
    for o in orders:
        if ", " not in o.name:
            continue
        city = o.name.split(", ")[-1].rsplit(" ", 1)[0]
        r = by_city[city]
        clustered += 1
        counts[city] += 1
        d = _km(o.target.lat_deg, o.target.lon_deg, r.lat_deg, r.lon_deg)
        max_dist[city] = max(max_dist.get(city, 0.0), d)
        assert d <= r.radius_km + 1.0
        inside += 1
    assert inside / len(orders) >= 0.80
    for city, n in counts.items():
        r = by_city[city]
        if n >= 30:
            assert max_dist[city] > 0.8 * r.radius_km
        assert abs(n / len(orders) - r.weight) <= 0.05
    scatter = [o for o in orders if ", " not in o.name]
    assert 0.10 <= len(scatter) / len(orders) <= 0.20
    for o in scatter:
        assert -60 <= o.target.lat_deg <= 70


def test_off_nadir_mix():
    orders = generate_orders(9, 5000, ANCHOR, PRESET_SPAN_H)
    counts = Counter(o.max_off_nadir_deg for o in orders)
    assert abs(counts[30.0] / 5000 - 0.40) <= 0.04


def test_priority_mix():
    orders = generate_orders(5, 5000, ANCHOR, PRESET_SPAN_H)
    counts = Counter(o.priority for o in orders)
    want = {1: 0.30, 2: 0.25, 3: 0.20, 4: 0.15, 5: 0.10}
    for p, w in want.items():
        assert abs(counts[p] / 5000 - w) <= 0.03
