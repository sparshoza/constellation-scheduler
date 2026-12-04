import type { FleetQuery, OrderFieldsFragment } from "@/gql/graphql";

// Test data in the API's shape. Orbit names here are placeholders, not real objects.

export const fleet: FleetQuery["fleet"] = [
  { satId: "SAT-01", orbitName: "TEST ORBIT A", norad: 90001, epoch: "2026-12-03T06:00:00+00:00" },
  { satId: "SAT-02", orbitName: "TEST ORBIT B", norad: 90002, epoch: "2026-12-03T05:40:00+00:00" },
];

export const scheduledOrder: OrderFieldsFragment = {
  id: "ord-1",
  name: "Harbour survey",
  lat: 51.9,
  lon: 4.4,
  windowStart: "2026-12-04T06:00:00+00:00",
  windowEnd: "2026-12-04T18:00:00+00:00",
  priority: 4,
  maxOffNadir: 30,
  status: "SCHEDULED",
  reason: {
    code: "SCHEDULED",
    text: "Scheduled on SAT-02 at 14:02 UTC, 12° off-nadir.",
    facts: {},
  },
  assignment: {
    orderId: "ord-1",
    opportunityId: "opp-1",
    satId: "SAT-02",
    start: "2026-12-04T14:02:00+00:00",
    end: "2026-12-04T14:02:15+00:00",
    offNadirDeg: 12.3,
  },
};

export const bumpedOrder: OrderFieldsFragment = {
  ...scheduledOrder,
  id: "ord-2",
  name: "Delta crops",
  priority: 1,
  status: "REJECTED",
  reason: {
    code: "BUMPED",
    text: "Bumped: R-1 (priority 5) now collects on SAT-01 at 09:10 UTC, too close to the 09:11 slot, and no other pass fits.",
    facts: {},
  },
  assignment: null,
};

export const submittedOrder: OrderFieldsFragment = {
  ...scheduledOrder,
  id: "ord-3",
  name: "Glacier front",
  status: "SUBMITTED",
  reason: null,
  assignment: null,
};

export const waitingOrder: OrderFieldsFragment = {
  ...scheduledOrder,
  id: "ord-4",
  name: "Ridge line",
  windowEnd: "2026-12-08T00:00:00+00:00",
  status: "SUBMITTED",
  reason: {
    code: "PAST_HORIZON",
    text: "Not decided yet: the window runs past the plan horizon, which ends Mon 7 Dec 06:00 UTC.",
    facts: {},
  },
  assignment: null,
};
