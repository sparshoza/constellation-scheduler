import type { OrderStatus } from "@/gql/graphql";

/** A collection takes 15 s, well under a pixel over 72 h, so every bar gets at least this width. */
export const MIN_BAR_PX = 3;

/** An order with its slot in the plan. Times are ISO strings, as the API sends them. */
export type PlacedOrder = { orderId: string; satId: string; start: string; end: string; status: OrderStatus };

/** One bar on the timeline: x and w in pixels from the left of the view, row by satellite. */
export type Bar = { orderId: string; satId: string; x: number; w: number; row: number; status: OrderStatus };

/**
 * Lay placed orders out as bars over the view [viewStart, viewEnd) (Unix ms) drawn widthPx wide.
 * Bars outside the view are dropped and bars across an edge are clipped to it. Rejected orders hold
 * no slot and draw nothing.
 */
export function layoutBars(
  placed: PlacedOrder[],
  sats: string[],
  viewStart: number,
  viewEnd: number,
  widthPx: number,
): Bar[] {
  const span = viewEnd - viewStart;
  if (span <= 0 || widthPx <= 0) return [];
  const rowOf = new Map(sats.map((satId, row) => [satId, row]));
  const px = (t: number) => ((t - viewStart) / span) * widthPx;

  const bars: Bar[] = [];
  for (const p of placed) {
    if (p.status === "REJECTED") continue;
    const row = rowOf.get(p.satId);
    if (row === undefined) continue;
    const start = Date.parse(p.start);
    const end = Date.parse(p.end);
    if (end <= viewStart || start >= viewEnd) continue;
    const left = px(Math.max(start, viewStart));
    const right = px(Math.min(end, viewEnd));
    const w = Math.max(MIN_BAR_PX, right - left);
    const x = Math.min(left, widthPx - w);
    bars.push({ orderId: p.orderId, satId: p.satId, x, w, row, status: p.status });
  }
  return bars;
}

export const ARROW_KEYS = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"] as const;
export type ArrowKey = (typeof ARROW_KEYS)[number];

export function isArrowKey(key: string): key is ArrowKey {
  return (ARROW_KEYS as readonly string[]).includes(key);
}

/**
 * The bar an arrow key moves the selection to: the previous or next bar in time on the same row,
 * or the nearest bar (by x) on the previous or next row that has bars. With nothing selected, the
 * first bar. Undefined at an edge.
 */
export function nextBar(bars: Bar[], current: Bar | undefined, key: ArrowKey): Bar | undefined {
  if (!current) return bars[0];
  if (key === "ArrowLeft" || key === "ArrowRight") {
    const row = bars.filter((b) => b.row === current.row).sort((a, b) => a.x - b.x);
    const i = row.findIndex((b) => b.orderId === current.orderId);
    return row[key === "ArrowLeft" ? i - 1 : i + 1];
  }
  const rows = [...new Set(bars.map((b) => b.row))].sort((a, b) => a - b);
  const target = rows[rows.indexOf(current.row) + (key === "ArrowUp" ? -1 : 1)];
  if (target === undefined) return undefined;
  return bars
    .filter((b) => b.row === target)
    .sort((a, b) => Math.abs(a.x - current.x) - Math.abs(b.x - current.x))[0];
}
