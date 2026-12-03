import { describe, expect, it } from "vitest";
import { formatSolveTime, formatUtc } from "./format";

describe("format", () => {
  it("writes UTC times as date, hours and minutes", () => {
    expect(formatUtc("2026-12-03T06:00:41+00:00")).toBe("2026-12-03 06:00 UTC");
  });

  it("rounds solve times to what a reader can compare", () => {
    expect(formatSolveTime(21)).toBe("0.02 s");
    expect(formatSolveTime(1834)).toBe("1.8 s");
    expect(formatSolveTime(30120)).toBe("30 s");
  });
});
