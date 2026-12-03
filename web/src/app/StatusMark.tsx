import type { OrderStatus } from "@/gql/graphql";
import { STATUS, STATUS_ORDER, statusLabel } from "./status";

/** The glyph's shapes in a 12 by 12 box, so the map can place and scale them in its own SVG. */
export function StatusGlyph({ status }: { status: OrderStatus }) {
  const { colour, glyph } = STATUS[status];
  return (
    <>
      {glyph === "ring" && <circle cx="6" cy="6" r="4.25" fill="none" stroke={colour} strokeWidth="1.5" />}
      {glyph === "dot" && <circle cx="6" cy="6" r="5" fill={colour} />}
      {glyph === "diamond" && <path d="M6 0.5 11.5 6 6 11.5 0.5 6Z" fill={colour} />}
      {glyph === "cross" && <path d="M2 2 10 10M10 2 2 10" stroke={colour} strokeWidth="2.25" strokeLinecap="round" />}
    </>
  );
}

/** The status glyph alone, for lists and legends. Decorative: pair it with the label. */
export function StatusMark({ status, size = 12 }: { status: OrderStatus; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true" focusable="false" className="shrink-0">
      <StatusGlyph status={status} />
    </svg>
  );
}

/** One line naming every status with its glyph: the key for the map and the timeline. */
export function StatusLegend() {
  return (
    <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted" aria-label="Order status key">
      {STATUS_ORDER.map((status) => (
        <li key={status} className="flex items-center gap-1.5">
          <StatusMark status={status} />
          {STATUS[status].label}
        </li>
      ))}
    </ul>
  );
}

/** Glyph plus label for one order, as the table and the detail rail show it. */
export function StatusTag({ status, reasonCode }: { status: OrderStatus; reasonCode: string | null | undefined }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <StatusMark status={status} />
      <span data-status-label>{statusLabel(status, reasonCode)}</span>
    </span>
  );
}
