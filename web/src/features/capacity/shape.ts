// Pure reshaping of the capacity API's per-satellite, per-bucket rows into the two views:
// fleet totals per UTC day, and one row per satellite over the whole horizon.

export type Bucket = { satId: string; start: string; end: string; planned: number; limit: number };
export type FleetDay = { day: string; planned: number; limit: number; pctFull: number };
export type SatRow = { satId: string; planned: number; limit: number; pctFull: number; free: number };

/** Percent full, with 0 (never NaN) when there is no capacity to fill. */
function pct(planned: number, limit: number): number {
  return limit > 0 ? (planned / limit) * 100 : 0;
}

/** The UTC calendar day of a timestamp written in any offset, as "2026-12-04". */
function utcDay(iso: string): string {
  return new Date(iso).toISOString().slice(0, 10);
}

/** Fleet-wide planned and limit per UTC day, in day order. A bucket belongs to the day it starts in. */
export function toFleetDays(buckets: readonly Bucket[]): FleetDay[] {
  const totals = new Map<string, { planned: number; limit: number }>();
  for (const bucket of buckets) {
    const day = utcDay(bucket.start);
    const total = totals.get(day) ?? { planned: 0, limit: 0 };
    total.planned += bucket.planned;
    total.limit += bucket.limit;
    totals.set(day, total);
  }
  return [...totals.entries()]
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([day, { planned, limit }]) => ({ day, planned, limit, pctFull: pct(planned, limit) }));
}

/** Each satellite's planned and limit over the whole horizon, ordered by satellite number. */
export function toSatRows(buckets: readonly Bucket[]): SatRow[] {
  const totals = new Map<string, { planned: number; limit: number }>();
  for (const bucket of buckets) {
    const total = totals.get(bucket.satId) ?? { planned: 0, limit: 0 };
    total.planned += bucket.planned;
    total.limit += bucket.limit;
    totals.set(bucket.satId, total);
  }
  return [...totals.entries()]
    .sort(([a], [b]) => a.localeCompare(b, "en", { numeric: true }))
    .map(([satId, { planned, limit }]) => ({
      satId,
      planned,
      limit,
      pctFull: pct(planned, limit),
      free: Math.max(0, limit - planned),
    }));
}

/** "0%", "<1%" for a little but not nothing, then whole percents. */
export function formatPct(pctFull: number): string {
  if (pctFull > 0 && pctFull < 1) return "<1%";
  return `${Math.round(pctFull)}%`;
}

const WEEKDAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "Fri 4 Dec" from a UTC day such as "2026-12-04". */
export function formatDay(day: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  return `${WEEKDAY[d.getUTCDay()]} ${d.getUTCDate()} ${MONTH[d.getUTCMonth()]}`;
}
