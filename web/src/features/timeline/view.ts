// The timeline's visible window: a whole-hour start and a span from 6 h to 72 h, always inside the
// planning horizon. Pure functions so the zoom and pan rules are tested without a DOM.

export const HOUR_MS = 3_600_000;
export const ZOOM_STEPS_H = [6, 12, 24, 48, 72] as const;

export type View = { start: number; spanH: number };
export type Horizon = { start: number; end: number };

const snap = (t: number) => Math.round(t / HOUR_MS) * HOUR_MS;

/** Keep the view inside the horizon. */
export function clampView(view: View, horizon: Horizon): View {
  const latest = horizon.end - view.spanH * HOUR_MS;
  const start = Math.max(horizon.start, Math.min(view.start, latest));
  return start === view.start ? view : { ...view, start };
}

/** A view of `spanH` hours centred on `middle`, snapped to a whole hour and kept inside the horizon. */
function centredOn(middle: number, spanH: number, horizon: Horizon): View {
  return clampView({ start: snap(middle - (spanH * HOUR_MS) / 2), spanH }, horizon);
}

/** One zoom step in or out, keeping the middle of the view. */
export function zoomView(view: View, horizon: Horizon, direction: "in" | "out"): View {
  const i = ZOOM_STEPS_H.indexOf(view.spanH as (typeof ZOOM_STEPS_H)[number]);
  const next = ZOOM_STEPS_H[direction === "in" ? i - 1 : i + 1];
  if (i === -1 || next === undefined) return view;
  return centredOn(view.start + (view.spanH * HOUR_MS) / 2, next, horizon);
}

/** How far one pan step moves at this span: a twelfth of the view, at least one hour. */
export function panStepH(spanH: number): number {
  return Math.max(1, Math.round(spanH / 12));
}

/** Move the view by whole hours (negative is earlier). */
export function panView(view: View, horizon: Horizon, hours: number): View {
  return clampView({ ...view, start: view.start + Math.round(hours) * HOUR_MS }, horizon);
}

const TICK_STEPS_H = [1, 2, 3, 6, 12, 24] as const;
/** Room one axis label ("Fri 06:00" at 12 px) needs before the next one starts. */
export const TICK_LABEL_PX = 64;

/** Hours between axis ticks: the finest step whose labels stay apart at this plot width. */
export function tickStepH(spanH: number, plotPx: number): number {
  const pxPerHour = spanH > 0 ? plotPx / spanH : 0;
  return TICK_STEPS_H.find((step) => step * pxPerHour >= TICK_LABEL_PX) ?? 24;
}

/** The same view if the slot is visible, else one of the same span centred on it. */
export function revealSlot(view: View, horizon: Horizon, start: number, end: number): View {
  const viewEnd = view.start + view.spanH * HOUR_MS;
  if (start >= view.start && end <= viewEnd) return view;
  return centredOn((start + end) / 2, view.spanH, horizon);
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** "Fri 06:00" in UTC. */
export function dayHour(t: number): string {
  const d = new Date(t);
  return `${DAYS[d.getUTCDay()]} ${String(d.getUTCHours()).padStart(2, "0")}:00`;
}

/** "Fri 00:00 to Mon 00:00 UTC (72 h)". */
export function describeView(view: View): string {
  return `${dayHour(view.start)} to ${dayHour(view.start + view.spanH * HOUR_MS)} UTC (${view.spanH} h)`;
}
