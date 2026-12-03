import type { PlanSummaryFieldsFragment } from "@/gql/graphql";
import { formatSolveTime } from "./format";
import { useShell } from "./useShell";

function Side({ name, plan }: { name: string; plan: PlanSummaryFieldsFragment | null | undefined }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-3">
      <span className="font-medium">{name}</span>
      {plan ? (
        <span>
          <span className="text-[length:var(--fs-figure)]">{plan.value}</span>
          <span className="text-muted"> value, </span>
          {plan.scheduledCount}
          <span className="text-muted"> orders, </span>
          {formatSolveTime(plan.solveMs)}
        </span>
      ) : (
        <span className="text-muted">not run</span>
      )}
    </div>
  );
}

/** CP-SAT against the greedy baseline on the same orders, read live from the latest runs. */
export function CompareStrip() {
  const shell = useShell();
  let body;
  if (shell.isPending) body = <p className="text-muted">Loading the latest runs.</p>;
  else if (shell.isError) body = <p className="text-negative">The latest runs could not be loaded.</p>;
  else if (!shell.data.compare) {
    body = <p className="text-muted">No schedule yet. Press Schedule to run CP-SAT and the greedy baseline.</p>;
  } else {
    body = (
      <div className="flex flex-col gap-2 sm:flex-row sm:gap-8">
        <Side name="CP-SAT" plan={shell.data.compare.cpsat} />
        <Side name="Greedy" plan={shell.data.compare.greedy} />
      </div>
    );
  }
  return (
    <section aria-labelledby="compare-title" className="flex flex-col gap-2 rounded-card border border-border bg-surface p-4">
      <h2 id="compare-title" className="text-[length:var(--fs-section)] font-medium">
        CP-SAT against greedy
      </h2>
      {body}
    </section>
  );
}
