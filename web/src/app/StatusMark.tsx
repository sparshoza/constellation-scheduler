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

const KEY = "flex flex-wrap items-center gap-x-4 gap-y-1 text-small text-muted";
const LEGEND_LABEL: Partial<Record<OrderStatus, string>> = {
  SUBMITTED: "Submitted or waiting",
  REJECTED: "Rejected or bumped",
};

/**
 * The map's key: each status with the glyph its targets use. Bumped orders are rejected ones and
 * waiting orders are submitted ones, so each shares its status's glyph.
 */
export function StatusLegend() {
  return (
    <ul className={KEY} aria-label="Map symbol key">
      {STATUS_ORDER.map((status) => (
        <li key={status} className="flex items-center gap-1.5">
          <StatusMark status={status} />
          {LEGEND_LABEL[status] ?? STATUS[status].label}
        </li>
      ))}
    </ul>
  );
}

/** A timeline bar in miniature, drawn the way the timeline draws that status. */
function BarSample({ status }: { status: OrderStatus }) {
  const { colour, bar } = STATUS[status];
  return (
    <svg width="16" height="8" viewBox="0 0 16 8" aria-hidden="true" focusable="false" className="shrink-0">
      {bar === "hatch" && (
        <defs>
          <pattern id="hatch-moved-key" width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="4" height="4" fill="var(--surface)" />
            <rect width="2" height="4" fill={colour} />
          </pattern>
        </defs>
      )}
      <rect
        x="0.5"
        y="0.5"
        width="15"
        height="7"
        rx="1"
        fill={bar === "hatch" ? "url(#hatch-moved-key)" : bar === "solid" ? colour : "var(--surface)"}
        stroke={bar === "solid" ? "none" : colour}
        strokeDasharray={bar === "dashed" ? "2 1" : undefined}
      />
    </svg>
  );
}

/** The timeline's key: the bar fill for each status that holds a slot. */
export function BarLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <ul className={KEY} aria-label="Timeline bar key">
        {STATUS_ORDER.filter((status) => STATUS[status].bar !== "none").map((status) => (
          <li key={status} className="flex items-center gap-1.5">
            <BarSample status={status} />
            {STATUS[status].label}
          </li>
        ))}
      </ul>
      <p className="text-small text-muted">Rejected and bumped orders hold no slot.</p>
    </div>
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
