"""Synthetic order scenario: busy regions at real city coordinates plus a scatter share.

All orders are synthetic. Names are generic survey templates with a city or a site number and
never name a company or customer. Generation uses a private random.Random(seed), so the same
seed gives the same orders on every platform.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from planner.model import OrderSpec, Target
from planner.params import PRESET_ORDER_COUNT, PRESET_SEED, PRESET_SPAN_H

EARTH_RADIUS_KM = 6371.0
SCATTER_SHARE = 0.15
SCATTER_LAT_RANGE = (-60.0, 70.0)

PRIORITIES = (1, 2, 3, 4, 5)
PRIORITY_WEIGHTS = (30, 25, 20, 15, 10)
OFF_NADIR_CHOICES = (20.0, 25.0, 30.0, 35.0, 40.0)
OFF_NADIR_WEIGHTS = (10, 20, 40, 20, 10)

MIN_WINDOW_H = 6.0
MAX_WINDOW_H = 48.0

NAME_TEMPLATES = (
    "Port survey",
    "Crop check",
    "Construction progress",
    "Flood extent",
    "Rail yard",
    "Solar farm",
)


@dataclass(frozen=True)
class Region:
    name: str
    lat_deg: float
    lon_deg: float
    radius_km: float
    weight: float


# Region weights sum to 1 - SCATTER_SHARE; the rest of the orders are scatter.
REGIONS: tuple[Region, ...] = (
    Region("Los Angeles", 34.05, -118.24, 120.0, 0.15),
    Region("Rotterdam", 51.92, 4.48, 80.0, 0.14),
    Region("Singapore", 1.35, 103.82, 60.0, 0.14),
    Region("Sao Paulo", -23.55, -46.63, 130.0, 0.11),
    Region("Nairobi", -1.29, 36.82, 100.0, 0.09),
    Region("Tokyo", 35.68, 139.69, 110.0, 0.13),
    Region("Sydney", -33.87, 151.21, 150.0, 0.09),
)


def _offset(lat_deg: float, lon_deg: float, dist_km: float, bearing_rad: float) -> Target:
    """Point reached from (lat, lon) by travelling dist_km along a great circle."""
    d = dist_km / EARTH_RADIUS_KM
    lat1 = math.radians(lat_deg)
    lon1 = math.radians(lon_deg)
    sin_lat2 = math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(bearing_rad)
    lat2 = math.asin(max(-1.0, min(1.0, sin_lat2)))
    lon2 = lon1 + math.atan2(
        math.sin(bearing_rad) * math.sin(d) * math.cos(lat1),
        math.cos(d) - math.sin(lat1) * math.sin(lat2),
    )
    lon_out = (math.degrees(lon2) + 180.0) % 360.0 - 180.0
    return Target(lat_deg=math.degrees(lat2), lon_deg=lon_out)


def generate_orders(
    seed: int,
    n: int,
    anchor_s: float,
    span_h: float,
    regions: tuple[Region, ...] = REGIONS,
) -> list[OrderSpec]:
    """n synthetic orders over [anchor_s, anchor_s + span_h hours].

    Each order is clustered in a region (uniform over the region disk) with probability equal
    to the region weight, or scattered with the remaining share: uniform latitude in -60..70
    and uniform longitude, so some scatter points fall in the ocean.
    """
    rng = random.Random(seed)
    span_s = span_h * 3600.0
    end_s = anchor_s + span_s
    min_len_s = MIN_WINDOW_H * 3600.0
    max_len_s = MAX_WINDOW_H * 3600.0
    start_hi = max(0.0, span_s - min_len_s)

    choices: list[Region | None] = [*regions, None]
    weights = [r.weight for r in regions] + [SCATTER_SHARE]
    orders: list[OrderSpec] = []
    for i in range(1, n + 1):
        region = rng.choices(choices, weights=weights)[0]
        if region is None:
            target = Target(
                lat_deg=rng.uniform(*SCATTER_LAT_RANGE),
                lon_deg=rng.uniform(-180.0, 180.0),
            )
            name = f"Survey site {i}"
        else:
            dist = region.radius_km * math.sqrt(rng.random())
            target = _offset(region.lat_deg, region.lon_deg, dist, rng.uniform(0.0, 2 * math.pi))
            name = f"{rng.choice(NAME_TEMPLATES)}, {region.name} {i}"
        start = anchor_s + rng.uniform(0.0, start_hi)
        end = min(start + rng.uniform(min_len_s, max_len_s), end_s)
        orders.append(
            OrderSpec(
                id=f"ORD-{i:04d}",
                name=name,
                target=target,
                window_start_s=start,
                window_end_s=end,
                priority=rng.choices(PRIORITIES, weights=PRIORITY_WEIGHTS)[0],
                max_off_nadir_deg=rng.choices(OFF_NADIR_CHOICES, weights=OFF_NADIR_WEIGHTS)[0],
            )
        )
    return orders


def preset_orders(anchor_s: float) -> list[OrderSpec]:
    return generate_orders(PRESET_SEED, PRESET_ORDER_COUNT, anchor_s, PRESET_SPAN_H)
