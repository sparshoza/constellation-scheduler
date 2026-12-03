import { formatUtc } from "@/app/format";
import { HORIZON_H } from "@/features/timeline/horizon";
import { HOUR_MS } from "@/features/timeline/view";

// Client-side checks that mirror the server's order validation (backend/sandboxes/services.py),
// with the same messages and the same camelCase field names the API's VALIDATION errors carry.

export type FieldName = "name" | "lat" | "lon" | "windowStart" | "windowEnd" | "priority" | "maxOffNadir";
export type RawForm = Record<FieldName, string>;
export type Errors = Partial<Record<FieldName, string>>;
export type Parsed = {
  name: string;
  lat: number;
  lon: number;
  windowStart: string;
  windowEnd: string;
  priority: number;
  maxOffNadir: number;
};

export const DEFAULT_NAME = "Check";
export const DEFAULT_MAX_OFF_NADIR = 30;
const MAX_NAME_LENGTH = 200;
const MAX_OFF_NADIR_LIMIT = 60;

function number(text: string): number {
  const t = text.trim();
  return t === "" ? NaN : Number(t);
}

/** A datetime-local value ("2026-12-04T14:00") read as UTC, in ms; NaN if it is not one. */
export function parseUtcLocal(text: string): number {
  const t = text.trim();
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(t)) return NaN;
  return Date.parse(`${t}${t.length === 16 ? ":00" : ""}Z`);
}

/**
 * Check the form against the server's rules. `now` is the current time in ms. The horizon is
 * now + 72 h; the server may clip it a little further, and its message is shown if it does.
 */
export function validateForm(raw: RawForm, now: number): { errors: Errors; value: Parsed | null } {
  const errors: Errors = {};
  const name = raw.name.trim() === "" ? DEFAULT_NAME : raw.name.trim();
  if (name.length > MAX_NAME_LENGTH) errors.name = `Use at most ${MAX_NAME_LENGTH} characters.`;

  const lat = number(raw.lat);
  if (!Number.isFinite(lat) || lat < -90 || lat > 90) errors.lat = "Latitude must be between -90 and 90 degrees.";
  const lon = number(raw.lon);
  if (!Number.isFinite(lon) || lon < -180 || lon > 180) errors.lon = "Longitude must be between -180 and 180 degrees.";

  const start = parseUtcLocal(raw.windowStart);
  const end = parseUtcLocal(raw.windowEnd);
  const horizonEnd = now + HORIZON_H * HOUR_MS;
  if (Number.isNaN(start)) errors.windowStart = "Give the window start as a UTC time.";
  if (Number.isNaN(end)) errors.windowEnd = "Give the window end as a UTC time.";
  else if (!Number.isNaN(start) && end <= start) errors.windowEnd = "The window must end after it starts.";
  else if (end <= now) errors.windowEnd = "The window is already over.";
  if (!errors.windowStart && !errors.windowEnd && start >= horizonEnd) {
    errors.windowStart = `The window must start before ${formatUtc(new Date(horizonEnd).toISOString())}.`;
  }

  const priority = number(raw.priority);
  if (!Number.isInteger(priority)) errors.priority = "Priority must be a whole number from 1 to 5.";
  else if (priority < 1 || priority > 5) errors.priority = "Priority must be from 1 to 5.";

  const maxOffNadir = number(raw.maxOffNadir);
  if (!Number.isFinite(maxOffNadir) || maxOffNadir <= 0 || maxOffNadir > MAX_OFF_NADIR_LIMIT) {
    errors.maxOffNadir = "Max off-nadir must be above 0 and at most 60 degrees.";
  }

  if (Object.keys(errors).length > 0) return { errors, value: null };
  return {
    errors,
    value: {
      name,
      lat,
      lon,
      windowStart: new Date(start).toISOString(),
      windowEnd: new Date(end).toISOString(),
      priority,
      maxOffNadir,
    },
  };
}
