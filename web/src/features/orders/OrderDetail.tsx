import type { ReactNode } from "react";
import { formatUtc } from "@/app/format";
import { StatusTag } from "@/app/StatusMark";
import { Button } from "@/components/ui/button";
import { useFleet, useOrderDetail } from "./queries";

function Field({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[88px_minmax(0,1fr)] gap-2">
      <dt className="text-muted">{term}</dt>
      <dd className="m-0">{children}</dd>
    </div>
  );
}

/** The orbit a satellite flies. The only place real orbit names and NORAD ids appear. */
function OrbitSource({ satId }: { satId: string }) {
  const fleet = useFleet();
  const sat = fleet.data?.fleet.find((s) => s.satId === satId);
  if (!sat) return null;
  return (
    <p className="text-muted">
      orbit: {sat.orbitName}, NORAD {sat.norad}
    </p>
  );
}

/** Where the selected order landed and why, with the reason exactly as the scheduler wrote it. */
export function OrderDetail({ orderId }: { orderId: string | null }) {
  const detail = useOrderDetail(orderId);

  if (orderId === null) {
    return <p className="text-muted">Select an order in the timeline or the table to read where it landed and why.</p>;
  }
  if (detail.isPending) return <p className="text-muted">Loading the order.</p>;
  if (detail.isError) {
    return (
      <p className="flex flex-wrap items-center gap-2 text-negative">
        This order could not be loaded.
        <Button size="sm" variant="ghost" onClick={() => void detail.refetch()}>
          Retry
        </Button>
      </p>
    );
  }
  const order = detail.data.order;
  if (!order) return <p className="text-muted">This order is no longer in your sandbox. Select another one.</p>;
  const slot = order.assignment;

  return (
    <article aria-labelledby="order-title" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <div className="flex flex-col">
          <h3 id="order-title" className="text-[length:var(--fs-figure)] font-medium">
            {order.name}
          </h3>
          <span data-order-id-label className="text-xs text-muted">
            {order.id}
          </span>
        </div>
        <StatusTag status={order.status} reasonCode={order.reason?.code} />
      </div>
      {order.reason ? (
        <p data-reason-code={order.reason.code}>{order.reason.text}</p>
      ) : (
        <p className="text-muted">No reason yet: this order has not been through a schedule run.</p>
      )}
      <dl className="m-0 flex flex-col gap-1.5">
        {slot && (
          <Field term="Slot">
            {slot.satId}, {formatUtc(slot.start)}, {Math.round(slot.offNadirDeg)}° off-nadir
            <OrbitSource satId={slot.satId} />
          </Field>
        )}
        <Field term="Priority">{order.priority} of 5</Field>
        <Field term="Window">
          {formatUtc(order.windowStart)} to {formatUtc(order.windowEnd)}
        </Field>
        <Field term="Target">
          {order.lat.toFixed(2)}, {order.lon.toFixed(2)}
        </Field>
        <Field term="Off-nadir">up to {order.maxOffNadir}°</Field>
      </dl>
    </article>
  );
}
