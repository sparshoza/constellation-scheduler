import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { GqlError, gqlRequest } from "@/api/client";
import { onSandboxRenewed } from "@/api/sandbox";
import { Button } from "@/components/ui/button";
import { AddRushOrderDocument, ResetSandboxDocument, RunScheduleDocument } from "@/gql/graphql";
import { formatSolveTime, formatUtc } from "./format";
import { useShell } from "./useShell";

type Notice = { tone: "info" | "error"; text: string };

function failure(error: unknown): Notice {
  const detail = error instanceof GqlError || error instanceof Error ? error.message : "Unknown error.";
  return { tone: "error", text: `The scheduler did not answer: ${detail}` };
}

function OrbitEpoch() {
  const shell = useShell();
  if (shell.isPending) return <span className="text-muted">Loading orbit epoch</span>;
  if (shell.isError) {
    return (
      <span className="flex items-center gap-2 text-negative">
        Orbit data could not be loaded.
        <Button size="sm" variant="ghost" onClick={() => void shell.refetch()}>
          Retry
        </Button>
      </span>
    );
  }
  // The snapshot's epoch is its newest element set, the same value the backend labels it with.
  return (
    <span>
      orbits epoch <span className="text-text">{formatUtc(shell.data.orbitSnapshot.epochMax)}</span>
    </span>
  );
}

export function Header() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<Notice | null>(null);
  const refresh = () => queryClient.invalidateQueries();

  useEffect(
    () =>
      onSandboxRenewed(() =>
        setNotice({ tone: "info", text: "Your previous sandbox is no longer available, so a fresh one started from today's preset." }),
      ),
    [],
  );

  const schedule = useMutation({
    mutationFn: () => gqlRequest(RunScheduleDocument),
    onSuccess: ({ runSchedule: result }) => {
      if (result.__typename === "RateLimited") {
        setNotice({ tone: "info", text: `Schedule runs again in ${Math.ceil(result.retryAfterSeconds)} s.` });
        return;
      }
      setNotice({ tone: "info", text: `Scheduled: value ${result.value}, solved in ${formatSolveTime(result.solveMs)}.` });
      void refresh();
    },
    onError: (error) => setNotice(failure(error)),
  });

  const rush = useMutation({
    mutationFn: () => gqlRequest(AddRushOrderDocument),
    onSuccess: ({ addRushOrder: result }) => {
      if (result.__typename === "Order") {
        setNotice({ tone: "info", text: `Rush order added: ${result.name}. Press Schedule to place it.` });
        void refresh();
      } else {
        setNotice({ tone: "error", text: result.message });
      }
    },
    onError: (error) => setNotice(failure(error)),
  });

  const reset = useMutation({
    mutationFn: () => gqlRequest(ResetSandboxDocument),
    onSuccess: () => {
      setNotice({ tone: "info", text: "Sandbox reset to today's preset." });
      void refresh();
    },
    onError: (error) => setNotice(failure(error)),
  });

  const busy = schedule.isPending || rush.isPending || reset.isPending;

  return (
    <header className="border-b border-border bg-surface px-4 py-4 sm:px-6">
      <div className="mx-auto flex max-w-[1392px] flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-[length:var(--fs-title)] leading-tight font-semibold tracking-[-0.01em]">
          Constellation Scheduler
        </h1>
        <p className="text-muted">synthetic orders on real public orbits</p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-muted">
          <OrbitEpoch />
        </p>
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
      </div>
      <p role="status" aria-live="polite" className={notice ? (notice.tone === "error" ? "text-negative" : "text-text") : "sr-only"}>
        {notice?.text}
      </p>
      </div>
    </header>
  );
}
