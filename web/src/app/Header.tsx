import { Button } from "@/components/ui/button";
import { ActionBar } from "@/features/actions/ActionBar";
import { formatUtc } from "./format";
import { useShell } from "./useShell";

function OrbitEpoch() {
  const shell = useShell();
  if (shell.isPending) return <span className="text-muted">Loading orbit data</span>;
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
      Orbits from CelesTrak, epoch <span className="text-text">{formatUtc(shell.data.orbitSnapshot.epochMax)}</span>
    </span>
  );
}

export function Header() {
  return (
    <header className="border-b border-border bg-surface px-4 py-4 sm:px-6">
      <div className="mx-auto flex max-w-[1392px] flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-[length:var(--fs-title)] leading-tight font-semibold tracking-[-0.01em]">
            Constellation Scheduler
          </h1>
          <p>Synthetic orders on real public orbits</p>
          <p className="text-muted">
            <OrbitEpoch />
          </p>
        </div>
        <ActionBar />
      </div>
    </header>
  );
}
