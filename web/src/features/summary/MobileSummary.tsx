import { formatUtc } from "@/app/format";
import { Header } from "@/app/Header";
import { Region } from "@/app/Region";
import { StatusTag } from "@/app/StatusMark";
import { STATUS_ORDER, statusLabel } from "@/app/status";
import { Button } from "@/components/ui/button";
import { CompareStrip } from "@/features/compare/CompareStrip";
import { useOrders } from "@/features/orders/queries";
import type { OrdersQuery } from "@/gql/graphql";

type Order = OrdersQuery["orders"][number];

const LABELS = [...STATUS_ORDER.map((s) => statusLabel(s, null)), "Bumped"];

/** How many orders carry each label, in a fixed order, leaving out labels no order has. */
function countByLabel(orders: Order[]): { label: string; status: Order["status"]; reasonCode: string | null; n: number }[] {
  return LABELS.flatMap((label) => {
    const matching = orders.filter((o) => statusLabel(o.status, o.reason?.code) === label);
    const first = matching[0];
    return first ? [{ label, status: first.status, reasonCode: first.reason?.code ?? null, n: matching.length }] : [];
  });
}

function OrderList() {
  const orders = useOrders();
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
  if (rows.length === 0) return <p className="text-muted">No orders in this sandbox yet.</p>;

  return (
    <>
      <ul aria-label="Orders by status" className="m-0 flex list-none flex-wrap gap-x-5 gap-y-2 p-0">
        {countByLabel(rows).map(({ label, status, reasonCode, n }) => (
          <li key={label} className="flex items-center gap-2">
            <StatusTag status={status} reasonCode={reasonCode} />
            <span className="text-figure font-medium">{n}</span>
          </li>
        ))}
      </ul>
      <ul aria-label="Orders with reasons" className="m-0 flex list-none flex-col p-0">
        {rows.map((order) => (
          <li key={order.id} className="flex flex-col gap-1 border-t border-rule py-3">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <p className="font-medium">
                {order.name} <span className="text-small font-normal text-muted">{order.id}</span>
              </p>
              <StatusTag status={order.status} reasonCode={order.reason?.code} />
            </div>
            {order.assignment && (
              <p className="text-muted">
                {order.assignment.satId}, {formatUtc(order.assignment.start)}
              </p>
            )}
            <p>{order.reason ? order.reason.text : <span className="text-muted">Not scheduled yet.</span>}</p>
          </li>
        ))}
      </ul>
    </>
  );
}

/**
 * The page below 768 px: what the plan is and why, without the map, the timeline or any action.
 * Those need the room of a wider screen; the summary says so instead of squeezing them.
 */
export function MobileSummary() {
  return (
    <div className="min-h-dvh">
      <Header readOnly />
      <main className="flex flex-col gap-3 p-4">
        <p className="text-muted">
          This is a read-only summary. On a screen at least 768 pixels wide you can run the schedule, add a rush order,
          check a new order and see the map and timeline.
        </p>
        <CompareStrip readOnly />
        <Region id="orders" title="Orders" note="Every order with its slot and the reason it landed there.">
          <OrderList />
        </Region>
      </main>
    </div>
  );
}
