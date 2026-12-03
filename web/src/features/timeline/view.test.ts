import { describe, expect, it } from "vitest";
import { HOUR_MS, ZOOM_STEPS_H, clampView, describeView, panStepH, panView, revealSlot, tickStepH, zoomView, type View } from "./view";

const h0 = Date.parse("2026-12-04T00:00:00Z"); // a Friday
const horizon = { start: h0, end: h0 + 72 * HOUR_MS };
const at = (hours: number) => h0 + hours * HOUR_MS;
const view = (startH: number, spanH: number): View => ({ start: at(startH), spanH });

describe("zoom", () => {
  it("steps through whole-hour spans between 6 h and 72 h", () => {
    expect(ZOOM_STEPS_H).toEqual([6, 12, 24, 48, 72]);
    expect(zoomView(view(0, 72), horizon, "in")).toEqual(view(12, 48));
    expect(zoomView(view(12, 48), horizon, "in")).toEqual(view(24, 24));
    expect(zoomView(view(24, 24), horizon, "out")).toEqual(view(12, 48));
  });

  it("keeps the middle of the view and snaps to whole hours", () => {
    // 12 h view centred on 15:00 zooms to 6 h starting at 12:00.
    expect(zoomView(view(9, 12), horizon, "in")).toEqual(view(12, 6));
    // 6 h view 01:00-07:00 (middle 04:00) zooms out to 12 h: 22:00 would leave the horizon, so it clamps to 00:00.
    expect(zoomView(view(1, 6), horizon, "out")).toEqual(view(0, 12));
  });

  it("stops at the ends of the zoom range", () => {
    expect(zoomView(view(0, 6), horizon, "in")).toEqual(view(0, 6));
    expect(zoomView(view(0, 72), horizon, "out")).toEqual(view(0, 72));
  });
});

describe("pan", () => {
  it("moves by whole hours and stays inside the horizon", () => {
    expect(panView(view(10, 6), horizon, 1)).toEqual(view(11, 6));
    expect(panView(view(10, 6), horizon, -3)).toEqual(view(7, 6));
    expect(panView(view(1, 6), horizon, -5)).toEqual(view(0, 6));
    expect(panView(view(60, 12), horizon, 4)).toEqual(view(60, 12));
  });

  it("pans further on wider views", () => {
    expect(panStepH(6)).toBe(1);
    expect(panStepH(12)).toBe(1);
    expect(panStepH(24)).toBe(2);
    expect(panStepH(48)).toBe(4);
  });

  it("clamps a view whose horizon moved on", () => {
    const later = { start: at(3), end: at(75) };
    expect(clampView(view(0, 72), later)).toEqual(view(3, 72));
    expect(clampView(view(1, 6), later)).toEqual(view(3, 6));
  });
});

describe("reveal", () => {
  it("leaves the view alone when the slot is already in it", () => {
    const v = view(0, 6);
    expect(revealSlot(v, horizon, at(2), at(2) + 15_000)).toBe(v);
  });

  it("centres an off-view slot on a whole hour", () => {
    expect(revealSlot(view(0, 6), horizon, at(40.5), at(40.5) + 15_000)).toEqual(view(38, 6));
    expect(revealSlot(view(30, 6), horizon, at(71.9), at(71.9) + 15_000)).toEqual(view(66, 6));
  });
});

describe("describeView", () => {
  it("names the visible range in UTC", () => {
    expect(describeView(view(0, 72))).toBe("Fri 00:00 to Mon 00:00 UTC (72 h)");
    expect(describeView(view(14, 6))).toBe("Fri 14:00 to Fri 20:00 UTC (6 h)");
  });
});

describe("tickStepH", () => {
  it("picks the finest step whose labels do not overlap at this width", () => {
    expect(tickStepH(72, 1000)).toBe(6); // 83 px apart
    expect(tickStepH(72, 600)).toBe(12); // 6 h would be 50 px apart
    expect(tickStepH(24, 300)).toBe(6);
    expect(tickStepH(6, 1000)).toBe(1);
  });

  it("falls back to a day when even that is crowded", () => {
    expect(tickStepH(72, 100)).toBe(24);
  });
});
