import { describe, expect, it } from "vitest";
import { splitAtAntimeridian } from "./tracks";

const p = (lat: number, lon: number) => ({ lat, lon });

describe("splitAtAntimeridian", () => {
  it("splits a track that crosses from 179.5 to -179.5 into two segments", () => {
    const track = [p(10, 178), p(11, 179.5), p(12, -179.5), p(13, -178)];
    expect(splitAtAntimeridian(track)).toEqual([
      [p(10, 178), p(11, 179.5)],
      [p(12, -179.5), p(13, -178)],
    ]);
  });

  it("splits a westbound crossing too", () => {
    const track = [p(0, -179), p(1, 179)];
    expect(splitAtAntimeridian(track)).toHaveLength(2);
  });

  it("does not split a track that crosses the prime meridian", () => {
    const track = [p(0, -1), p(1, 0), p(2, 1.5)];
    expect(splitAtAntimeridian(track)).toEqual([track]);
  });

  it("does not split at a jump of exactly 180 degrees", () => {
    const track = [p(0, -90), p(1, 90)];
    expect(splitAtAntimeridian(track)).toHaveLength(1);
  });

  it("splits at every crossing of a multi-crossing track", () => {
    const track = [p(0, 170), p(1, -170), p(2, -100), p(3, 100), p(4, 170), p(5, -175)];
    const segments = splitAtAntimeridian(track);
    expect(segments.map((s) => s.length)).toEqual([1, 2, 2, 1]);
    expect(segments.flat()).toEqual(track);
  });

  it("keeps extra fields on each point", () => {
    const [first, second] = splitAtAntimeridian([
      { t: 1, lat: 0, lon: 179 },
      { t: 2, lat: 0, lon: -179 },
    ]);
    expect(first?.[0]?.t).toBe(1);
    expect(second?.[0]?.t).toBe(2);
  });

  it("returns no segments for no points and one segment for one point", () => {
    expect(splitAtAntimeridian([])).toEqual([]);
    expect(splitAtAntimeridian([p(5, 5)])).toEqual([[p(5, 5)]]);
  });
});
