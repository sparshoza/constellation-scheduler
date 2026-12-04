import { formatSolveTime } from "@/app/format";
import { useShell } from "@/app/useShell";
import type { PlanSummaryFieldsFragment } from "@/gql/graphql";

type Summary = PlanSummaryFieldsFragment | null | undefined;

/** One solver's run: its value as a bar against the larger of the two, then the figures. */
function Side({ name, plan, max, ink }: { name: string; plan: Summary; max: number; ink: string }) {
  return (
    <div className="grid grid-cols-[var(--label-col)_minmax(0,1fr)] items-center gap-x-3 gap-y-1 sm:grid-cols-[var(--label-col)_minmax(0,15rem)_auto]">
      <span className="font-medium">{name}</span>
      {plan ? (
        <>
          <span className="h-2 rounded-chip bg-raised" aria-hidden="true">
            <span
              className="block h-2 rounded-chip"
              style={{ width: `${max > 0 ? (plan.value / max) * 100 : 0}%`, background: ink }}
            />
          </span>
          <span className="col-start-2 sm:col-start-3">
            <span className="text-figure">{plan.value}</span>
            <span className="text-muted"> value, </span>
            {plan.scheduledCount}
            <span className="text-muted"> orders, </span>
            {formatSolveTime(plan.solveMs)}
          </span>
        </>
      ) : (
        <span className="text-muted">not run</span>
      )}
    </div>
  );
}

/** The trade in one line, only when both runs exist. */
function difference(cpsat: PlanSummaryFieldsFragment, greedy: PlanSummaryFieldsFragment): string {
  // Over the live size or time budget no CP-SAT model is built, so there is no trade to report.
  if (cpsat.status === "TOO_LARGE") return "Too large for a live CP-SAT solve: this plan is the greedy fallback, topped up.";
  const value = cpsat.value - greedy.value;
  const orders = cpsat.scheduledCount - greedy.scheduledCount;
  if (value === 0 && orders === 0) return "Both place the same value and the same number of orders.";
  const sign = (n: number) => (n > 0 ? `+${n}` : `${n}`);
  return `CP-SAT against greedy: ${sign(value)} value, ${sign(orders)} orders.`;
}

/** CP-SAT against the greedy baseline on the same orders, read live from the latest runs. */
export function CompareStrip({ readOnly = false }: { readOnly?: boolean }) {
  const shell = useShell();
  let body;
  if (shell.isPending) body = <p className="text-muted">Loading the latest runs.</p>;
  else if (shell.isError) body = <p className="text-negative">The latest runs could not be loaded.</p>;
  else if (!shell.data.compare || (!shell.data.compare.cpsat && !shell.data.compare.greedy)) {
    body = (
      <p className="text-muted">
        {readOnly
          ? "No schedule has run in this sandbox yet."
          : "No schedule yet. Press Schedule to run CP-SAT and the greedy baseline."}
      </p>
    );
  } else {
    const { cpsat, greedy } = shell.data.compare;
    const max = Math.max(cpsat?.value ?? 0, greedy?.value ?? 0);
    body = (
      <div className="flex flex-col gap-2">
        <Side name="CP-SAT" plan={cpsat} max={max} ink="var(--primary)" />
        <Side name="Greedy" plan={greedy} max={max} ink="var(--control)" />
        {cpsat && greedy && <p className="text-muted">{difference(cpsat, greedy)}</p>}
      </div>
    );
  }
  return (
    <section aria-labelledby="compare-title" className="flex flex-col gap-2 rounded-card border border-border bg-surface p-4">
      <h2 id="compare-title" className="text-section font-medium">
        CP-SAT against greedy
      </h2>
      {body}
    </section>
  );
}
