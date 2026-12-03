import { useEffect, useRef } from "react";
import { formatUtc } from "@/app/format";
import { StatusTag } from "@/app/StatusMark";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { selectOrder, useSelection } from "@/state/selection";
import { useOrders } from "./queries";

/**
 * Every order with its status, slot and reason: the text alternative to the map and timeline, and
 * the keyboard path through the orders.
 */
export function OrderTable() {
  const orders = useOrders();
  const { selectedOrderId } = useSelection();
  const body = useRef<HTMLTableSectionElement>(null);
  const scroller = useRef<HTMLDivElement>(null);

  // Keep the selected row in view when the selection comes from the timeline. Only the table's own
  // box scrolls; the page stays where the visitor is reading.
  useEffect(() => {
    const box = scroller.current;
    if (!selectedOrderId || !box || !body.current) return;
    const row = [...body.current.rows].find((r) => r.dataset.orderId === selectedOrderId);
    if (!row) return;
    const header = box.querySelector("thead")?.offsetHeight ?? 0;
    const top = row.offsetTop - header;
    const bottom = row.offsetTop + row.offsetHeight - box.clientHeight;
    if (box.scrollTop > top) box.scrollTop = top;
    else if (box.scrollTop < bottom) box.scrollTop = bottom;
  }, [selectedOrderId]);

  if (orders.isPending) return <p className="text-muted">Loading orders.</p>;
  if (orders.isError) {
    return (
      <p className="flex flex-wrap items-center gap-2 text-negative">
        Orders could not be loaded.
        <Button size="sm" variant="ghost" onClick={() => void orders.refetch()}>
          Retry
        </Button>
      </p>
    );
  }
  const rows = orders.data.orders;
  if (rows.length === 0) return <p className="text-muted">No orders in this sandbox. Press Reset to load today's preset.</p>;

  return (
    <div ref={scroller} className="relative max-h-(--table-max-h) scroll-pt-10 overflow-auto border-y border-border">
      <table aria-label="Orders" className="w-full border-collapse text-left">
        <thead className="sticky top-0 bg-surface text-muted">
          <tr className="border-b border-border">
            <th scope="col" className="px-3 py-2 font-medium">Order</th>
            <th scope="col" className="px-3 py-2 font-medium">Priority</th>
            <th scope="col" className="px-3 py-2 font-medium">Status</th>
            <th scope="col" className="px-3 py-2 font-medium">Slot</th>
            <th scope="col" className="px-3 py-2 font-medium">Reason</th>
          </tr>
        </thead>
        <tbody ref={body}>
          {rows.map((order) => {
            const selected = order.id === selectedOrderId;
            const slot = order.assignment;
            return (
              <tr
                key={order.id}
                data-order-id={order.id}
                data-reason-code={order.reason?.code ?? ""}
                onClick={() => selectOrder(order.id, slot?.satId ?? null)}
                className={cn("cursor-pointer border-b border-rule align-top last:border-b-0", selected ? "bg-raised outline-(length:--selected-ring) -outline-offset-2 outline-text outline-solid" : "hover:bg-ground")}
              >
                <td className="px-3 py-2">
                  <button
                    type="button"
                    aria-pressed={selected}
                    onClick={(event) => {
                      event.stopPropagation();
                      selectOrder(order.id, slot?.satId ?? null);
                    }}
                    className="rounded-chip text-left font-medium"
                  >
                    {order.name}
                  </button>
                  {/* Reasons name other orders by id, so the id sits under the name. */}
                  <div className="text-small text-muted">{order.id}</div>
                </td>
                <td className="px-3 py-2">{order.priority}</td>
                <td className="px-3 py-2">
                  <StatusTag status={order.status} reasonCode={order.reason?.code} />
                </td>
                <td className="px-3 py-2 whitespace-nowrap">
                  {slot ? (
                    <>
                      {slot.satId}
                      <span className="text-muted">, {formatUtc(slot.start)}</span>
                    </>
                  ) : (
                    <span className="text-muted">none</span>
                  )}
                </td>
                <td data-reason className="min-w-(--reason-min-w) px-3 py-2">
                  {order.reason ? order.reason.text : <span className="text-muted">Not scheduled yet.</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
