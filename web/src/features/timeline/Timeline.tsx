import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { STATUS } from "@/app/status";
import { formatUtc } from "@/app/format";
import { Button } from "@/components/ui/button";
import { selectOrder, selectSat, useSelection } from "@/state/selection";
import { useFleet, useOrders } from "@/features/orders/queries";
import { isArrowKey, layoutBars, nextBar, type Bar, type PlacedOrder } from "./layout";

const HOUR_MS = 3_600_000;
const VIEW_H = 72;
const LABEL_W = 56;
const ROW_H = 14;
const BAR_H = 8;
const AXIS_H = 20;
const HIT_W = 11;
const TICK_LABEL_W = 60;

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** "Thu 06:00" in UTC, for axis ticks. */
function tickLabel(t: number): string {
  const d = new Date(t);
  return `${DAYS[d.getUTCDay()]} ${String(d.getUTCHours()).padStart(2, "0")}:00`;
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Width of an element, followed as it resizes. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry?.contentRect.width ?? 0));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/**
 * After new plan data arrives, a bar whose order changed slot slides once from its old place to the
 * new one (transform only, 300 ms ease-out). None under prefers-reduced-motion, and none on resize.
 */
function useMoveAnimation(svg: RefObject<SVGSVGElement | null>, bars: Bar[], version: number) {
  const previous = useRef<{ version: number; at: Map<string, { x: number; y: number }> }>({ version, at: new Map() });
  useLayoutEffect(() => {
    const at = new Map(bars.map((b) => [b.orderId, { x: b.x, y: b.row * ROW_H }]));
    const before = previous.current;
    previous.current = { version, at };
    if (before.version === version || before.at.size === 0 || prefersReducedMotion() || !svg.current) return;
    for (const node of svg.current.querySelectorAll<SVGGElement>("[data-bar]")) {
      const id = node.dataset.bar ?? "";
      const from = before.at.get(id);
      const to = at.get(id);
      if (!from || !to || (from.x === to.x && from.y === to.y)) continue;
      node.style.transition = "none";
      node.style.transform = `translate(${from.x - to.x}px, ${from.y - to.y}px)`;
      void node.getBoundingClientRect();
      node.style.transition = "transform var(--duration-move) var(--ease-out)";
      node.style.transform = "";
    }
  }, [svg, bars, version]);
}

/** One row per satellite over the next 72 hours; a bar for each collection, drawn by status. */
export function Timeline() {
  const orders = useOrders();
  const fleet = useFleet();
  const { selectedOrderId, selectedSatId } = useSelection();
  const [box, width] = useWidth<HTMLDivElement>();
  const svg = useRef<SVGSVGElement>(null);
  const [viewStart] = useState(() => Math.floor(Date.now() / HOUR_MS) * HOUR_MS);
  const viewEnd = viewStart + VIEW_H * HOUR_MS;

  const sats = useMemo(() => (fleet.data?.fleet ?? []).map((s) => s.satId).sort(), [fleet.data]);
  const ordersById = useMemo(() => new Map((orders.data?.orders ?? []).map((o) => [o.id, o])), [orders.data]);
  const placed = useMemo<PlacedOrder[]>(
    () =>
      (orders.data?.orders ?? []).flatMap((o) =>
        o.assignment ? [{ orderId: o.id, satId: o.assignment.satId, start: o.assignment.start, end: o.assignment.end, status: o.status }] : [],
      ),
    [orders.data],
  );
  const plotW = Math.max(0, width - LABEL_W);
  const bars = useMemo(() => layoutBars(placed, sats, viewStart, viewEnd, plotW), [placed, sats, viewStart, viewEnd, plotW]);
  useMoveAnimation(svg, bars, orders.dataUpdatedAt);

  const onKeyDown = (event: KeyboardEvent<SVGSVGElement>) => {
    if (!isArrowKey(event.key)) return;
    event.preventDefault();
    const next = nextBar(bars, bars.find((b) => b.orderId === selectedOrderId), event.key);
    if (next) selectOrder(next.orderId, next.satId);
  };

  let body;
  if (orders.isPending || fleet.isPending) body = <p className="text-muted">Loading the plan.</p>;
  else if (orders.isError || fleet.isError) {
    body = (
      <p className="flex flex-wrap items-center gap-2 text-negative">
        The plan could not be loaded.
        <Button size="sm" variant="ghost" onClick={() => void Promise.all([orders.refetch(), fleet.refetch()])}>
          Retry
        </Button>
      </p>
    );
  } else if (placed.length === 0) {
    body = <p className="text-muted">No collections planned yet. Press Schedule to place the orders.</p>;
  }

  const height = AXIS_H + sats.length * ROW_H;
  const ticks = [];
  for (let t = viewStart + (6 - (new Date(viewStart).getUTCHours() % 6)) * HOUR_MS; t < viewEnd; t += 6 * HOUR_MS) ticks.push(t);
  const xOf = (t: number) => LABEL_W + ((t - viewStart) / (viewEnd - viewStart)) * plotW;

  return (
    <div ref={box} className="min-w-0">
      {body ?? (
        <>
          <p id="timeline-keys" className="sr-only">
            Arrow keys move between collections. The selected order shows in the order detail.
          </p>
          <svg
            ref={svg}
            width={width}
            height={height}
            role="group"
            aria-label={`Collections from ${formatUtc(new Date(viewStart).toISOString())} for ${VIEW_H} hours`}
            aria-describedby="timeline-keys"
            tabIndex={0}
            onKeyDown={onKeyDown}
            className="block rounded-chip [&:focus:not(:focus-visible)]:outline-none"
          >
            <defs>
              <pattern id="hatch-moved" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <rect width="4" height="4" fill="var(--surface)" />
                <rect width="2" height="4" fill="var(--status-moved)" />
              </pattern>
            </defs>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={xOf(t)} x2={xOf(t)} y1={AXIS_H - 4} y2={height} stroke="var(--rule)" />
                {xOf(t) + TICK_LABEL_W <= width && (
                  <text x={xOf(t) + 3} y={12} style={{ fontSize: "var(--fs-small)" }} fill="var(--muted)">
                    {tickLabel(t)}
                  </text>
                )}
              </g>
            ))}
            {sats.map((satId, row) => {
              const y = AXIS_H + row * ROW_H;
              const active = satId === selectedSatId;
              return (
                <g key={satId} onClick={() => selectSat(satId)} className="cursor-pointer">
                  {active && <rect x={0} y={y} width={width} height={ROW_H} fill="var(--raised)" />}
                  <text x={0} y={y + ROW_H - 3} style={{ fontSize: "var(--fs-small)" }} fill={active ? "var(--text)" : "var(--muted)"}>
                    {satId}
                  </text>
                </g>
              );
            })}
            {bars.map((bar) => {
              const order = ordersById.get(bar.orderId);
              const style = STATUS[bar.status];
              const selected = bar.orderId === selectedOrderId;
              const y = AXIS_H + bar.row * ROW_H + (ROW_H - BAR_H) / 2;
              return (
                <g
                  key={bar.orderId}
                  data-bar={bar.orderId}
                  onClick={() => selectOrder(bar.orderId, bar.satId)}
                  className="cursor-pointer"
                >
                  <title>{`${order?.name ?? bar.orderId}: ${style.label} on ${bar.satId}`}</title>
                  {/* A 3 px bar is too thin to hit; a wider transparent target sits under it. */}
                  <rect
                    x={LABEL_W + bar.x + bar.w / 2 - HIT_W / 2}
                    y={AXIS_H + bar.row * ROW_H}
                    width={HIT_W}
                    height={ROW_H}
                    fill="transparent"
                  />
                  <rect
                    x={LABEL_W + bar.x}
                    y={y}
                    width={bar.w}
                    height={BAR_H}
                    rx={1}
                    fill={style.bar === "hatch" ? "url(#hatch-moved)" : style.bar === "solid" ? style.colour : "var(--surface)"}
                    stroke={selected ? "var(--text)" : style.bar === "solid" ? "none" : style.colour}
                    strokeWidth={selected ? 2 : 1}
                    strokeDasharray={style.bar === "dashed" ? "2 1" : undefined}
                  />
                </g>
              );
            })}
          </svg>
        </>
      )}
    </div>
  );
}
