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

/** The title, the data credit and, unless the page is the read-only summary, the actions. */
export function Header({ readOnly = false }: { readOnly?: boolean }) {
  return (
    <header className="border-b border-border bg-surface py-4">
      {/* Same width and side padding as the main grid, so the title lines up with the panels. */}
      <div className="mx-auto flex max-w-page flex-wrap px-4 sm:px-6 items-start justify-between gap-x-6 gap-y-3">
        <div className="flex flex-col gap-1">
          <h1 className="text-title leading-tight font-semibold tracking-title">
            Constellation Scheduler
          </h1>
          <p>Synthetic orders on real public orbits</p>
          <p className="text-muted">
            <OrbitEpoch />
          </p>
        </div>
        {!readOnly && <ActionBar />}
      </div>
    </header>
  );
}
