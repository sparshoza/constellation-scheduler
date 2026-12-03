import { describe, expect, it } from "vitest";
import { formatDay, formatPct, toFleetDays, toSatRows, type Bucket } from "./shape";

const b = (satId: string, start: string, planned: number, limit: number): Bucket => ({
  satId,
  start,
  end: start,
  planned,
  limit,
});

describe("toFleetDays", () => {
  it("sums planned and limit across satellites and buckets of one UTC day", () => {
    const days = toFleetDays([
      b("SAT-01", "2026-12-04T00:00:00+00:00", 3, 12),
      b("SAT-02", "2026-12-04T00:00:00+00:00", 6, 12),
      b("SAT-01", "2026-12-04T06:00:00+00:00", 0, 12),
    ]);
    expect(days).toEqual([{ day: "2026-12-04", planned: 9, limit: 36, pctFull: 25 }]);
  });

  it("splits days at 00:00 UTC, whatever offset the timestamp is written in", () => {
    const days = toFleetDays([
      b("SAT-01", "2026-12-04T18:00:00+00:00", 1, 10),
      b("SAT-01", "2026-12-05T00:00:00+00:00", 2, 10),
      // 23:00 on the 4th in UTC, written as 01:00 on the 5th at +02:00
      b("SAT-02", "2026-12-05T01:00:00+02:00", 4, 10),
    ]);
    expect(days.map((d) => d.day)).toEqual(["2026-12-04", "2026-12-05"]);
    expect(days[0]).toMatchObject({ planned: 5, limit: 20, pctFull: 25 });
    expect(days[1]).toMatchObject({ planned: 2, limit: 10, pctFull: 20 });
  });

  it("returns days in order even when the buckets arrive shuffled", () => {
    const days = toFleetDays([b("SAT-01", "2026-12-06T00:00:00Z", 1, 2), b("SAT-01", "2026-12-04T00:00:00Z", 1, 2)]);
    expect(days.map((d) => d.day)).toEqual(["2026-12-04", "2026-12-06"]);
  });

  it("gives 0, not NaN, when the limit is 0", () => {
    const [day] = toFleetDays([b("SAT-01", "2026-12-04T00:00:00Z", 0, 0)]);
    expect(day?.pctFull).toBe(0);
  });

  it("is empty for no buckets", () => {
    expect(toFleetDays([])).toEqual([]);
  });
});

describe("toSatRows", () => {
  it("gives each satellite its percent full and free slots over the whole horizon", () => {
    const rows = toSatRows([
      b("SAT-02", "2026-12-04T00:00:00Z", 6, 12),
      b("SAT-01", "2026-12-04T00:00:00Z", 3, 12),
      b("SAT-01", "2026-12-04T06:00:00Z", 1, 12),
    ]);
    expect(rows).toEqual([
      { satId: "SAT-01", planned: 4, limit: 24, pctFull: (4 / 24) * 100, free: 20 },
      { satId: "SAT-02", planned: 6, limit: 12, pctFull: 50, free: 6 },
    ]);
  });

  it("gives 0 percent and 0 free for a satellite with no limit", () => {
    expect(toSatRows([b("SAT-03", "2026-12-04T00:00:00Z", 0, 0)])).toEqual([
      { satId: "SAT-03", planned: 0, limit: 0, pctFull: 0, free: 0 },
    ]);
  });

  it("never reports negative free slots", () => {
    const [row] = toSatRows([b("SAT-01", "2026-12-04T00:00:00Z", 8, 6)]);
    expect(row?.free).toBe(0);
  });

  it("orders satellites by number", () => {
    const rows = toSatRows([b("SAT-10", "2026-12-04T00:00:00Z", 0, 1), b("SAT-02", "2026-12-04T00:00:00Z", 0, 1)]);
    expect(rows.map((r) => r.satId)).toEqual(["SAT-02", "SAT-10"]);
  });
});

describe("formatting", () => {
  it("rounds percents and keeps a little distinct from nothing", () => {
    expect(formatPct(0)).toBe("0%");
    expect(formatPct(0.4)).toBe("<1%");
    expect(formatPct(24.6)).toBe("25%");
    expect(formatPct(100)).toBe("100%");
  });

  it("names a UTC day", () => {
    expect(formatDay("2026-12-04")).toBe("Fri 4 Dec");
  });
});
