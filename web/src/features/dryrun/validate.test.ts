import { describe, expect, it } from "vitest";
import { validateForm, type RawForm } from "./validate";

const NOW = Date.parse("2026-12-04T10:30:00Z");

const good: RawForm = {
  name: "Harbour check",
  lat: "51.9",
  lon: "4.4",
  windowStart: "2026-12-04T12:00",
  windowEnd: "2026-12-04T20:00",
  priority: "3",
  maxOffNadir: "30",
};

const check = (patch: Partial<RawForm>) => validateForm({ ...good, ...patch }, NOW);

describe("validateForm", () => {
  it("parses a good form into the API input, reading window times as UTC", () => {
    const { errors, value } = check({});
    expect(errors).toEqual({});
    expect(value).toEqual({
      name: "Harbour check",
      lat: 51.9,
      lon: 4.4,
      windowStart: "2026-12-04T12:00:00.000Z",
      windowEnd: "2026-12-04T20:00:00.000Z",
      priority: 3,
      maxOffNadir: 30,
    });
  });

  it("defaults a blank name to Check", () => {
    expect(check({ name: "  " }).value?.name).toBe("Check");
  });

  it("limits the name to 200 characters", () => {
    expect(check({ name: "x".repeat(201) }).errors.name).toBe("Use at most 200 characters.");
  });

  it.each([
    ["lat", "90.5", "Latitude must be between -90 and 90 degrees."],
    ["lat", "-91", "Latitude must be between -90 and 90 degrees."],
    ["lat", "", "Latitude must be between -90 and 90 degrees."],
    ["lat", "north", "Latitude must be between -90 and 90 degrees."],
    ["lon", "180.1", "Longitude must be between -180 and 180 degrees."],
    ["lon", "-181", "Longitude must be between -180 and 180 degrees."],
    ["priority", "0", "Priority must be from 1 to 5."],
    ["priority", "6", "Priority must be from 1 to 5."],
    ["priority", "2.5", "Priority must be a whole number from 1 to 5."],
    ["maxOffNadir", "0", "Max off-nadir must be above 0 and at most 60 degrees."],
    ["maxOffNadir", "61", "Max off-nadir must be above 0 and at most 60 degrees."],
    ["windowStart", "", "Give the window start as a UTC time."],
    ["windowEnd", "", "Give the window end as a UTC time."],
  ] as const)("rejects %s = %j", (field, input, message) => {
    const { errors, value } = check({ [field]: input });
    expect(errors[field]).toBe(message);
    expect(value).toBeNull();
  });

  it("accepts the edges of every range", () => {
    expect(check({ lat: "-90", lon: "180", priority: "1", maxOffNadir: "60" }).errors).toEqual({});
    expect(check({ lat: "90", lon: "-180", priority: "5", maxOffNadir: "0.1" }).errors).toEqual({});
  });

  it("rejects a window that ends before it starts", () => {
    expect(check({ windowEnd: "2026-12-04T11:00" }).errors.windowEnd).toBe("The window must end after it starts.");
  });

  it("rejects a window that is already over", () => {
    const { errors } = check({ windowStart: "2026-12-03T08:00", windowEnd: "2026-12-04T10:00" });
    expect(errors.windowEnd).toBe("The window is already over.");
  });

  it("rejects a window that starts at or past the 72 hour horizon", () => {
    const { errors } = check({ windowStart: "2026-12-07T10:30", windowEnd: "2026-12-07T20:00" });
    expect(errors.windowStart).toBe("The window must start before 2026-12-07 10:30 UTC.");
    expect(check({ windowStart: "2026-12-07T10:29", windowEnd: "2026-12-07T20:00" }).errors.windowStart).toBeUndefined();
  });

  it("reports every bad field at once, keyed by the API field names", () => {
    const { errors } = check({ lat: "99", lon: "200", priority: "9" });
    expect(Object.keys(errors).sort()).toEqual(["lat", "lon", "priority"]);
  });
});
