import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { gqlRequest } from "@/api/client";
import { formatSolveTime, formatUtc } from "@/app/format";
import { Header } from "@/app/Header";
import { WORKSPACE_MIN_PX } from "@/app/layout";
import { Region } from "@/app/Region";
import { StatusTag } from "@/app/StatusMark";
import { STATUS_ORDER, statusLabel } from "@/app/status";
import { useShell } from "@/app/useShell";
import { RenewalNotice } from "@/features/actions/RenewalNotice";
import { Button } from "@/components/ui/button";
import { CompareStrip } from "@/features/compare/CompareStrip";
import { useOrders } from "@/features/orders/queries";
import { RunScheduleDocument, type OrdersQuery } from "@/gql/graphql";
import { claimFirstRun } from "./firstRun";

type Order = OrdersQuery["orders"][number];

const LABELS = [...STATUS_ORDER.map((s) => statusLabel(s, null)), "Waiting", "Bumped"];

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
 * With no plan in the sandbox yet, runs one schedule as the page loads, so a phone visitor sees
 * real reasons. Once per page load; a rate-limited run says when the next can run and stops there.
 */
function FirstRun() {
  const shell = useShell();
  const queryClient = useQueryClient();
  const run = useMutation({
    mutationFn: () => gqlRequest(RunScheduleDocument),
    onSuccess: ({ runSchedule }) => {
      if (runSchedule.__typename === "Plan") void queryClient.invalidateQueries();
    },
  });
  const noPlan = shell.isSuccess && !shell.data.compare?.cpsat && !shell.data.compare?.greedy;
  const { mutate } = run;
  useEffect(() => {
    if (noPlan && claimFirstRun()) mutate();
  }, [noPlan, mutate]);

  let text = "";
  if (run.isPending) text = "Running a first schedule for this sandbox.";
  else if (run.isError) text = `The first schedule did not run: ${run.error.message}`;
  else if (run.data?.runSchedule.__typename === "Plan") {
    const plan = run.data.runSchedule;
    text = `Ran a first schedule: value ${plan.value}, solved in ${formatSolveTime(plan.solveMs)}.`;
  } else if (run.data?.runSchedule.__typename === "RateLimited") {
    const seconds = Math.max(1, Math.ceil(run.data.runSchedule.retryAfterSeconds));
    text = `Schedule runs again in ${seconds} s. Reload the page then to see a plan.`;
  }
  return (
    <p role="status" aria-label="First schedule" className={text ? (run.isError ? "text-negative" : "") : "sr-only"}>
      {text}
    </p>
  );
}

/**
 * The page below the workspace width: what the plan is and why, without the map, the timeline or any action.
 * Those need the room of a wider screen; the summary says so instead of squeezing them.
 */
export function MobileSummary() {
  return (
    <div className="min-h-dvh">
      <Header readOnly />
      <main className="flex flex-col gap-3 p-4">
        <p className="text-muted">
          This is a summary of the plan. On a screen at least {WORKSPACE_MIN_PX} pixels wide you can change the plan:
          run the schedule, add a rush order, check a new order and see the map and timeline.
        </p>
        <FirstRun />
        <CompareStrip readOnly />
        <Region id="orders" title="Orders" note="Every order with its slot and the reason it landed there.">
          <OrderList />
        </Region>
      </main>
      <RenewalNotice />
    </div>
  );
}
