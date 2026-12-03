import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { gqlRequest } from "@/api/client";
import { onSandboxRenewed } from "@/api/sandbox";
import { formatSolveTime } from "@/app/format";
import { Button } from "@/components/ui/button";
import {
  AddRushOrderDocument,
  ResetSandboxDocument,
  RunScheduleDocument,
  type RunScheduleMutation,
} from "@/gql/graphql";
import { RenewalToast } from "./RenewalToast";

type Notice = { tone: "info" | "error"; text: string };
type RunResult = RunScheduleMutation["runSchedule"];

function detail(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

function failure(error: unknown): Notice {
  return { tone: "error", text: `The scheduler did not answer: ${detail(error)}` };
}

const retryText = (seconds: number) => `Schedule runs again in ${Math.max(1, Math.ceil(seconds))} s`;

function runNotice(result: RunResult): Notice {
  if (result.__typename === "RateLimited") return { tone: "info", text: `${retryText(result.retryAfterSeconds)}.` };
  return { tone: "info", text: `Scheduled: value ${result.value}, solved in ${formatSolveTime(result.solveMs)}.` };
}

type RushOutcome =
  | { kind: "refused"; message: string }
  | { kind: "added"; name: string; run: RunResult }
  | { kind: "added-run-failed"; name: string; error: unknown };

/** Add a rush order, then re-plan so it takes its slot. No run when the server refuses the order. */
async function addRushAndSchedule(): Promise<RushOutcome> {
  const { addRushOrder: added } = await gqlRequest(AddRushOrderDocument);
  if (added.__typename !== "Order") return { kind: "refused", message: added.message };
  try {
    const { runSchedule } = await gqlRequest(RunScheduleDocument);
    return { kind: "added", name: added.name, run: runSchedule };
  } catch (error) {
    return { kind: "added-run-failed", name: added.name, error };
  }
}

function rushNotice(outcome: RushOutcome): Notice {
  switch (outcome.kind) {
    case "refused":
      return { tone: "info", text: outcome.message };
    case "added-run-failed":
      return { tone: "error", text: `Rush order added: ${outcome.name}. The schedule run failed: ${detail(outcome.error)}` };
    case "added": {
      const run = outcome.run;
      if (run.__typename === "RateLimited") {
        return {
          tone: "info",
          text: `Rush order added: ${outcome.name}. ${retryText(run.retryAfterSeconds)}; press Schedule then to place it.`,
        };
      }
      return {
        tone: "info",
        text: `Rush order added: ${outcome.name}. Schedule ran: value ${run.value}, solved in ${formatSolveTime(run.solveMs)}.`,
      };
    }
  }
}

/**
 * Schedule, Add rush order and Reset, with one line saying what the last action did. A sandbox
 * renewal shows as a separate toast so it never hides an action's result.
 */
export function ActionBar() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [renewed, setRenewed] = useState(false);
  const refresh = () => void queryClient.invalidateQueries();

  const closeToast = useCallback(() => setRenewed(false), []);

  useEffect(() => onSandboxRenewed(() => setRenewed(true)), []);

  const schedule = useMutation({
    mutationFn: () => gqlRequest(RunScheduleDocument),
    onSuccess: ({ runSchedule }) => {
      setNotice(runNotice(runSchedule));
      if (runSchedule.__typename === "Plan") refresh();
    },
    onError: (error) => setNotice(failure(error)),
  });

  const rush = useMutation({
    mutationFn: addRushAndSchedule,
    onSuccess: (outcome) => {
      setNotice(rushNotice(outcome));
      if (outcome.kind !== "refused") refresh();
    },
    onError: (error) => setNotice(failure(error)),
  });

  const reset = useMutation({
    mutationFn: () => gqlRequest(ResetSandboxDocument),
    onSuccess: () => {
      setNotice({ tone: "info", text: "Sandbox reset to today's preset." });
      refresh();
    },
    onError: (error) => setNotice(failure(error)),
  });

  const busy = schedule.isPending || rush.isPending || reset.isPending;

  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={busy} onClick={() => schedule.mutate()}>
          {schedule.isPending ? "Scheduling" : "Schedule"}
        </Button>
        <Button disabled={busy} onClick={() => rush.mutate()}>
          {rush.isPending ? "Adding rush order" : "Add rush order"}
        </Button>
        <Button variant="ghost" disabled={busy} onClick={() => reset.mutate()}>
          {reset.isPending ? "Resetting" : "Reset"}
        </Button>
      </div>
      <p
        role="status"
        aria-label="Action result"
        aria-live="polite"
        className={notice ? (notice.tone === "error" ? "text-negative sm:text-right" : "text-text sm:text-right") : "sr-only"}
      >
        {notice?.text}
      </p>
      {renewed && <RenewalToast onDismiss={closeToast} />}
    </div>
  );
}
