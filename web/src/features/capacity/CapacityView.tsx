import { useQuery } from "@tanstack/react-query";
import { gqlRequest } from "@/api/client";
import { Button } from "@/components/ui/button";
import { CapacityDocument } from "@/gql/graphql";
import { formatDay, formatPct, toFleetDays, toSatRows } from "./shape";

const BUCKET_HOURS = 6;

/** Capacity changes with every schedule run, so it is a normal query: the action bar's refresh renews it. */
function useCapacity() {
  return useQuery({
    queryKey: ["capacity", BUCKET_HOURS],
    queryFn: () => gqlRequest(CapacityDocument, { bucketHours: BUCKET_HOURS }),
    select: (data) => ({ days: toFleetDays(data.capacity), sats: toSatRows(data.capacity) }),
  });
}

/**
 * One ratio against its own limit: a track, a fill from the left, and the figures in text. The fill
 * is one neutral ink, so how full it is shows in its length and in the printed percent, never in colour.
 */
function Meter({ name, pctFull, free, label }: { name: string; pctFull: number; free: number; label: string }) {
  return (
    <li data-meter={label} className="grid grid-cols-[var(--label-col)_minmax(0,1fr)] items-center gap-x-3 gap-y-0.5">
      <span className="font-medium">{name}</span>
      <span className="h-2 rounded-chip bg-raised" aria-hidden="true">
        <span className="block h-2 rounded-chip bg-primary" style={{ width: `${Math.min(100, Math.max(0, pctFull))}%` }} />
      </span>
      <span className="col-start-2 text-muted">
        <span className="text-text">{formatPct(pctFull)} full</span>, {free.toLocaleString("en-US")} free
      </span>
    </li>
  );
}

/** Per-satellite percent full and free slots over the horizon, and the fleet total for each UTC day. */
export function CapacityView() {
  const capacity = useCapacity();
  if (capacity.isPending) return <p className="text-muted">Loading capacity.</p>;
  if (capacity.isError) {
    return (
      <p className="flex flex-wrap items-center gap-2 text-negative">
        Capacity could not be loaded.
        <Button size="sm" variant="ghost" onClick={() => void capacity.refetch()}>
          Retry
        </Button>
      </p>
    );
  }
  const { days, sats } = capacity.data;
  if (sats.length === 0) return <p className="text-muted">No capacity to show yet.</p>;

  return (
    <div className="flex flex-col gap-4">
      <section aria-labelledby="capacity-fleet-title" className="flex flex-col gap-2">
        <h3 id="capacity-fleet-title" className="font-medium">
          Fleet by day
        </h3>
        <ul aria-label="Fleet capacity by day" className="m-0 grid list-none gap-3 p-0 sm:grid-cols-2 lg:grid-cols-4">
          {days.map((day) => (
            <Meter key={day.day} label="day" name={formatDay(day.day)} pctFull={day.pctFull} free={Math.max(0, day.limit - day.planned)} />
          ))}
        </ul>
        <p className="text-small text-muted">Days are UTC. The first and last days can be partial, because the horizon is 72 hours.</p>
      </section>
      <section aria-labelledby="capacity-sats-title" className="flex flex-col gap-2 border-t border-rule pt-4">
        <h3 id="capacity-sats-title" className="font-medium">
          By satellite, next 72 hours
        </h3>
        <ul aria-label="Capacity by satellite" className="m-0 grid list-none gap-x-6 gap-y-3 p-0 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {sats.map((sat) => (
            <Meter key={sat.satId} label="sat" name={sat.satId} pctFull={sat.pctFull} free={sat.free} />
          ))}
        </ul>
      </section>
      <p className="text-muted">Free means free capacity, not guaranteed access over a given place.</p>
    </div>
  );
}
