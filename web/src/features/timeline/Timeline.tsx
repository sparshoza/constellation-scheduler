import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from "react";
import { STATUS } from "@/app/status";
import { Button } from "@/components/ui/button";
import { selectOrder, selectSat, useSelection } from "@/state/selection";
import { useFleet, useOrders } from "@/features/orders/queries";
import { HORIZON_H, useCurrentHour } from "./horizon";
import { isArrowKey, layoutBars, nextBar, type Bar, type PlacedOrder } from "./layout";
import {
  HOUR_MS,
  TICK_LABEL_PX,
  ZOOM_STEPS_H,
  clampView,
  dayHour,
  describeView,
  panStepH,
  panView,
  revealSlot,
  tickStepH,
  zoomView,
  type View,
} from "./view";

const LABEL_W = 56;
const ROW_H = 14;
const BAR_H = 8;
const AXIS_H = 20;
const HIT_W = 11;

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

type Named = { name: string } | undefined;

/** How a bar is named to assistive tech and in its tooltip: order, id, status, satellite and time. */
function barName(bar: Bar, order: Named, start: string | undefined): string {
  const when = start ? ` at ${dayHour(Date.parse(start))} UTC` : "";
  return `${order?.name ?? bar.orderId} (${bar.orderId}), ${STATUS[bar.status].label} on ${bar.satId}${when}`;
}

/** One row per satellite over the next 72 hours; a bar for each collection, drawn by status. */
export function Timeline() {
  const orders = useOrders();
  const fleet = useFleet();
  const { selectedOrderId, selectedSatId } = useSelection();
  const [box, width] = useWidth<HTMLDivElement>();
  const svg = useRef<SVGSVGElement>(null);
  const horizonStart = useCurrentHour();
  const horizon = useMemo(() => ({ start: horizonStart, end: horizonStart + HORIZON_H * HOUR_MS }), [horizonStart]);
  const [chosenView, setView] = useState<View>({ start: horizonStart, spanH: HORIZON_H });
  // Derived on every render, so a view left behind by the moving horizon is pulled back inside it.
  const view = clampView(chosenView, horizon);
  const viewStart = view.start;
  const viewEnd = view.start + view.spanH * HOUR_MS;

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

  // An order selected elsewhere (the table, later the map) that lies outside the view pans the view
  // to it. Adjusted during render when the selection changes, rather than in an effect.
  const [revealed, setRevealed] = useState<string | null>(null);
  if (selectedOrderId !== revealed) {
    setRevealed(selectedOrderId);
    const slot = selectedOrderId ? ordersById.get(selectedOrderId)?.assignment : null;
    if (slot) setView(revealSlot(view, horizon, Date.parse(slot.start), Date.parse(slot.end)));
  }

  const zoom = (direction: "in" | "out") => setView(zoomView(view, horizon, direction));
  const pan = (steps: number) => setView(panView(view, horizon, steps * panStepH(view.spanH)));
  const selectedBar = bars.find((b) => b.orderId === selectedOrderId);
  const selectedOrder = selectedBar ? ordersById.get(selectedBar.orderId) : undefined;
  const selectedName = selectedBar ? barName(selectedBar, selectedOrder, selectedOrder?.assignment?.start) : null;
  const atEarliest = viewStart <= horizon.start;
  const atLatest = viewEnd >= horizon.end;

  const onKeyDown = (event: KeyboardEvent<SVGSVGElement>) => {
    const key = event.key;
    let handled = true;
    if (key === "+" || key === "=") zoom("in");
    else if (key === "-" || key === "_") zoom("out");
    else if (key === "[" || (event.shiftKey && key === "ArrowLeft")) pan(-1);
    else if (key === "]" || (event.shiftKey && key === "ArrowRight")) pan(1);
    else if (isArrowKey(key) && !event.shiftKey) {
      const next = nextBar(bars, bars.find((b) => b.orderId === selectedOrderId), key);
      if (next) selectOrder(next.orderId, next.satId);
    } else handled = false;
    if (handled) event.preventDefault();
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
  const step = tickStepH(view.spanH, plotW) * HOUR_MS;
  const ticks = [];
  for (let t = Math.floor(viewStart / step) * step + step; t < viewEnd; t += step) ticks.push(t);
  const xOf = (t: number) => LABEL_W + ((t - viewStart) / (viewEnd - viewStart)) * plotW;

  return (
    <div ref={box} className="min-w-0">
      {body ?? (
        <>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <p data-testid="timeline-range" aria-live="polite">
              {describeView(view)}
            </p>
            <div className="flex flex-wrap gap-1">
              <Button size="sm" disabled={atEarliest} onClick={() => pan(-1)}>
                Earlier
              </Button>
              <Button size="sm" disabled={atLatest} onClick={() => pan(1)}>
                Later
              </Button>
              <Button size="sm" disabled={view.spanH === ZOOM_STEPS_H[0]} onClick={() => zoom("in")}>
                Zoom in
              </Button>
              <Button size="sm" disabled={view.spanH === HORIZON_H} onClick={() => zoom("out")}>
                Zoom out
              </Button>
            </div>
          </div>
          <p data-testid="timeline-selection" className="sr-only" aria-live="polite">
            {selectedName ? `Selected: ${selectedName}` : ""}
          </p>
          <p id="timeline-keys" className="sr-only">
            Arrow keys move between collections. Plus and minus zoom. The bracket keys, or Shift with the
            left and right arrows, move the view by hours. The selected order shows in the order detail.
          </p>
          <svg
            ref={svg}
            width={width}
            height={height}
            role="group"
            aria-label={`Collections, ${describeView(view)}`}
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
                {xOf(t) + TICK_LABEL_PX <= width && (
                  <text x={xOf(t) + 3} y={12} style={{ fontSize: "var(--fs-small)" }} fill="var(--muted)">
                    {dayHour(t)}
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
                  <text
                    x={0}
                    y={y + ROW_H - 3}
                    style={{ fontSize: "var(--fs-small)", fontWeight: active ? 600 : 400 }}
                    fill={active ? "var(--text)" : "var(--muted)"}
                  >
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
              const name = barName(bar, order, order?.assignment?.start);
              return (
                <g
                  key={bar.orderId}
                  data-bar={bar.orderId}
                  role="img"
                  aria-label={name}
                  onClick={() => selectOrder(bar.orderId, bar.satId)}
                  className="cursor-pointer"
                >
                  <title>{name}</title>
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
