"""GraphQL input types and their conversion to the service inputs."""

from __future__ import annotations

from datetime import datetime

import strawberry

from backend.sandboxes.services import OrderInput as ServiceOrderInput
from planner.params import DEFAULT_MAX_OFF_NADIR_DEG


@strawberry.input(description="A synthetic order. Times are UTC and must carry a UTC offset.")
class OrderInput:
    name: str
    lat: float
    lon: float
    window_start: datetime
    window_end: datetime
    priority: int
    max_off_nadir: float = DEFAULT_MAX_OFF_NADIR_DEG

    def to_service(self) -> ServiceOrderInput:
        return ServiceOrderInput(
            name=self.name,
            lat=self.lat,
            lon=self.lon,
            window_start=self.window_start,
            window_end=self.window_end,
            priority=self.priority,
            max_off_nadir=self.max_off_nadir,
        )


@strawberry.input
class KeyedOrderInput:
    key: str
    input: OrderInput
