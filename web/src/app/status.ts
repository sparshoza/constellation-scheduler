import type { OrderStatus } from "@/gql/graphql";

/** How each order status is drawn. Colour is never the only cue: each has a glyph and a bar fill. */
export const STATUS: Record<
  OrderStatus,
  { label: string; colour: string; glyph: "ring" | "dot" | "diamond" | "cross"; bar: "dashed" | "solid" | "hatch" | "none" }
> = {
  SUBMITTED: { label: "Submitted", colour: "var(--status-submitted)", glyph: "ring", bar: "dashed" },
  SCHEDULED: { label: "Scheduled", colour: "var(--status-scheduled)", glyph: "dot", bar: "solid" },
  MOVED: { label: "Moved", colour: "var(--status-moved)", glyph: "diamond", bar: "hatch" },
  REJECTED: { label: "Rejected", colour: "var(--status-rejected)", glyph: "cross", bar: "none" },
};

export const STATUS_ORDER: OrderStatus[] = ["SUBMITTED", "SCHEDULED", "MOVED", "REJECTED"];

/**
 * The label shown for an order. It follows the status, except that a rejected order whose reason is
 * BUMPED (it held a slot and lost it to higher-priority work) reads "Bumped".
 */
export function statusLabel(status: OrderStatus, reasonCode: string | null | undefined): string {
  if (status === "REJECTED" && reasonCode === "BUMPED") return "Bumped";
  return STATUS[status].label;
}
