import { describe, expect, it } from "vitest";
import { MIN_BAR_PX, layoutBars, nextBar, type Bar, type PlacedOrder } from "./layout";

const viewStart = Date.parse("2026-12-04T00:00:00Z");
const viewEnd = Date.parse("2026-12-04T10:00:00Z"); // 10 h over 1000 px: 100 px per hour
const sats = ["SAT-01", "SAT-02", "SAT-03"];

function placed(orderId: string, satId: string, start: string, end: string, status: PlacedOrder["status"] = "SCHEDULED"): PlacedOrder {
  return { orderId, satId, start, end, status };
}

describe("layoutBars", () => {
  it("places a bar by time on its satellite's row", () => {
    const bars = layoutBars(
      [placed("o-1", "SAT-02", "2026-12-04T02:00:00Z", "2026-12-04T03:30:00Z", "MOVED")],
      sats,
      viewStart,
      viewEnd,
      1000,
    );
    expect(bars).toEqual([{ orderId: "o-1", satId: "SAT-02", x: 200, w: 150, row: 1, status: "MOVED" }]);
  });

  it("gives a short collection the 3 px minimum width", () => {
    const [bar] = layoutBars(
      [placed("o-1", "SAT-01", "2026-12-04T05:00:00Z", "2026-12-04T05:00:15Z")],
      sats,
      viewStart,
      viewEnd,
      1000,
    );
    expect(MIN_BAR_PX).toBe(3);
    expect(bar?.x).toBe(500);
    expect(bar?.w).toBe(3);
  });

  it("keeps a minimum-width bar at the right edge inside the view", () => {
    const [bar] = layoutBars(
      [placed("o-1", "SAT-01", "2026-12-04T09:59:59Z", "2026-12-04T10:00:00Z")],
      sats,
      viewStart,
      viewEnd,
      1000,
    );
    expect(bar).toMatchObject({ x: 997, w: 3 });
  });

  it("clips bars to the view and drops bars outside it", () => {
    const bars = layoutBars(
      [
        placed("before", "SAT-01", "2026-12-03T22:00:00Z", "2026-12-03T23:00:00Z"),
        placed("straddle-start", "SAT-01", "2026-12-03T23:00:00Z", "2026-12-04T01:00:00Z"),
        placed("straddle-end", "SAT-03", "2026-12-04T09:00:00Z", "2026-12-04T11:00:00Z"),
        placed("after", "SAT-03", "2026-12-04T10:00:00Z", "2026-12-04T11:00:00Z"),
      ],
      sats,
      viewStart,
      viewEnd,
      1000,
    );
    expect(bars.map((b) => b.orderId)).toEqual(["straddle-start", "straddle-end"]);
    expect(bars[0]).toMatchObject({ x: 0, w: 100, row: 0 });
    expect(bars[1]).toMatchObject({ x: 900, w: 100, row: 2 });
  });

  it("skips satellites that have no row and rejected orders", () => {
    const bars = layoutBars(
      [
        placed("unknown", "SAT-99", "2026-12-04T02:00:00Z", "2026-12-04T03:00:00Z"),
        placed("rejected", "SAT-01", "2026-12-04T02:00:00Z", "2026-12-04T03:00:00Z", "REJECTED"),
      ],
      sats,
      viewStart,
      viewEnd,
      1000,
    );
    expect(bars).toEqual([]);
  });

  it("lays out against a zoomed and panned window", () => {
    // 6 h from 02:00 over 600 px: 100 px per hour.
    const start = Date.parse("2026-12-04T02:00:00Z");
    const bars = layoutBars(
      [
        placed("in", "SAT-01", "2026-12-04T05:30:00Z", "2026-12-04T05:30:15Z"),
        placed("early", "SAT-01", "2026-12-04T01:00:00Z", "2026-12-04T01:00:15Z"),
        placed("late", "SAT-02", "2026-12-04T08:00:00Z", "2026-12-04T08:00:15Z"),
      ],
      sats,
      start,
      start + 6 * 3_600_000,
      600,
    );
    expect(bars).toEqual([{ orderId: "in", satId: "SAT-01", x: 350, w: 3, row: 0, status: "SCHEDULED" }]);
  });

  it("returns nothing for an empty view or width", () => {
    const one = [placed("o-1", "SAT-01", "2026-12-04T02:00:00Z", "2026-12-04T03:00:00Z")];
    expect(layoutBars(one, sats, viewStart, viewStart, 1000)).toEqual([]);
    expect(layoutBars(one, sats, viewStart, viewEnd, 0)).toEqual([]);
  });
});

describe("nextBar", () => {
  const bar = (orderId: string, row: number, x: number): Bar => ({ orderId, satId: `SAT-0${row + 1}`, x, w: 3, row, status: "SCHEDULED" });
  const a = bar("a", 0, 10);
  const b = bar("b", 0, 200);
  const c = bar("c", 2, 190);
  const d = bar("d", 2, 20);
  const bars = [b, a, c, d];

  it("starts at the first bar when nothing is selected", () => {
    expect(nextBar(bars, undefined, "ArrowRight")).toBe(b);
  });

  it("moves along a row in time order and stops at its ends", () => {
    expect(nextBar(bars, a, "ArrowRight")).toBe(b);
    expect(nextBar(bars, b, "ArrowLeft")).toBe(a);
    expect(nextBar(bars, b, "ArrowRight")).toBeUndefined();
  });

  it("jumps to the nearest bar on the next row that has bars, skipping empty rows", () => {
    expect(nextBar(bars, b, "ArrowDown")).toBe(c);
    expect(nextBar(bars, a, "ArrowDown")).toBe(d);
    expect(nextBar(bars, d, "ArrowUp")).toBe(a);
    expect(nextBar(bars, a, "ArrowUp")).toBeUndefined();
  });
});
