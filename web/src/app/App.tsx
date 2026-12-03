import { CapacityView } from "@/features/capacity/CapacityView";
import { CompareStrip } from "@/features/compare/CompareStrip";
import { WorldMap } from "@/features/map/WorldMap";
import { DryRunForm } from "@/features/dryrun/DryRunForm";
import { OrderDetail } from "@/features/orders/OrderDetail";
import { OrderTable } from "@/features/orders/OrderTable";
import { Timeline } from "@/features/timeline/Timeline";
import { useSelection } from "@/state/selection";
import { Header } from "./Header";
import { Region } from "./Region";
import { StatusLegend } from "./StatusMark";

function SelectedOrder() {
  const { selectedOrderId } = useSelection();
  return <OrderDetail orderId={selectedOrderId} />;
}

// One screen (spec section 9): header, then map over timeline beside the order rail, then the
// solver comparison, the order table and capacity across the full width. Regions without content
// yet keep their frame so the layout reads the same before and after they fill.
export function App() {
  return (
    <div className="min-h-dvh">
      <Header />
      <main className="mx-auto grid max-w-[1440px] gap-3 p-4 sm:p-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <Region
          id="map"
          title="Map"
          note="Targets by status, and the ground track of the selected satellite."
          aside={<StatusLegend />}
          className="lg:col-start-1"
        >
          <WorldMap />
        </Region>
        <Region id="detail" title="Order detail" className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
          <SelectedOrder />
          <section aria-labelledby="dry-run-title" className="mt-4 flex flex-col gap-2 border-t border-rule pt-4">
            <h3 id="dry-run-title" className="font-medium">
              Can we take this?
            </h3>
            <p className="text-muted">Ask whether the current plan has room for one more order.</p>
            <DryRunForm />
          </section>
        </Region>
        <Region
          id="timeline"
          title="Timeline"
          note="One row per satellite over the next 72 hours, times in UTC. Select a bar to read its reason."
          aside={<StatusLegend />}
          className="lg:col-start-1"
        >
          <Timeline />
        </Region>
        <div className="lg:col-span-2">
          <CompareStrip />
        </div>
        <Region
          id="orders"
          title="Orders"
          note="Every order with its slot and the reason it landed there."
          className="lg:col-span-2"
        >
          <OrderTable />
        </Region>
        <Region id="capacity" title="Capacity" note="How full each satellite is, and free slots by day." className="lg:col-span-2">
          <CapacityView />
        </Region>
      </main>
    </div>
  );
}
