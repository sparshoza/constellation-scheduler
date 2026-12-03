import { CompareStrip } from "./CompareStrip";
import { Header } from "./Header";
import { Region } from "./Region";
import { StatusLegend } from "./StatusMark";

// One screen (spec section 9): header, then map over timeline beside the order rail, then the
// solver comparison and capacity across the full width. Regions without content yet keep their
// frame so the layout reads the same before and after they fill.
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
          className="min-h-[360px] lg:col-start-1"
        />
        <Region
          id="detail"
          title="Order detail"
          note="Select an order to read where it landed and why."
          className="lg:col-start-2 lg:row-span-2 lg:row-start-1"
        >
          <section aria-labelledby="dry-run-title" className="mt-4 flex flex-col gap-2 border-t border-rule pt-4">
            <h3 id="dry-run-title" className="font-medium">
              Can we take this?
            </h3>
            <p className="text-muted">A dry run against the current plan. Nothing is stored.</p>
          </section>
        </Region>
        <Region
          id="timeline"
          title="Timeline"
          note="One row per satellite over the next 72 hours."
          className="min-h-[280px] lg:col-start-1"
        />
        <div className="lg:col-span-2">
          <CompareStrip />
        </div>
        <Region id="capacity" title="Capacity" note="How full each satellite is, and free slots by day." className="lg:col-span-2" />
      </main>
    </div>
  );
}
