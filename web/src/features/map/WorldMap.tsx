import { useQuery } from "@tanstack/react-query";
import { geoEqualEarth, geoPath } from "d3-geo";
import { useMemo, type MouseEvent } from "react";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import land110m from "world-atlas/land-110m.json";
import { StatusGlyph } from "@/app/StatusMark";
import { STATUS, STATUS_ORDER, statusLabel } from "@/app/status";
import { gqlRequest } from "@/api/client";
import { cn } from "@/lib/utils";
import { GroundTracksDocument } from "@/gql/graphql";
import { useOrders } from "@/features/orders/queries";
import { HOUR_MS } from "@/features/timeline/view";
import { pickPoint, usePick } from "@/state/pick";
import { selectOrder, useSelection } from "@/state/selection";
import { splitAtAntimeridian } from "./tracks";

const W = 960;
const H = 480;
const GLYPH_PX = 9;
const SELECTED_SCALE = 1.7;
const HIT_R = 8;
/**
 * The ground track covers the selected satellite's next few hours: about four orbits, enough to see
 * where it goes next without the 72 h band that piles up at the poles and hides the targets.
 */
export const TRACK_HOURS = 6;
/** One sample a minute: 361 points for 6 h, smooth at this scale. */
export const TRACK_STEP_S = 60;
const MINUTE_MS = 60_000;

// Equal Earth keeps land areas true to size, so a cluster of targets reads as a cluster, and it
// still shows the whole globe in one frame. The land comes bundled with the app (Natural Earth
// 110m through world-atlas): no tiles, no key, no request at runtime.
const topology = land110m as unknown as Topology<{ land: GeometryCollection }>;
const projection = geoEqualEarth().fitSize([W, H], { type: "Sphere" });
const pathOf = geoPath(projection);
const SPHERE_PATH = pathOf({ type: "Sphere" }) ?? "";
const LAND_PATH = pathOf(feature(topology, topology.objects.land)) ?? "";

function project(lon: number, lat: number): [number, number] | null {
  return projection([lon, lat]);
}

/**
 * The selected satellite's track from the minute it is fetched to TRACK_HOURS later, so "the next
 * 6 hours" is literal. A fetched track is reused for 15 minutes, then refetched when shown again.
 */
function useGroundTrack(satId: string | null) {
  return useQuery({
    queryKey: ["groundTrack", satId, TRACK_HOURS, TRACK_STEP_S],
    queryFn: () => {
      const from = Math.floor(Date.now() / MINUTE_MS) * MINUTE_MS;
      const fromTime = new Date(from).toISOString();
      const toTime = new Date(from + TRACK_HOURS * HOUR_MS).toISOString();
      return gqlRequest(GroundTracksDocument, { satIds: [satId ?? ""], fromTime, toTime, stepSeconds: TRACK_STEP_S });
    },
    enabled: satId !== null,
    staleTime: 15 * MINUTE_MS,
    select: (data) => data.groundTracks[0]?.points ?? [],
  });
}

/**
 * The world map: every order as a target drawn with its status glyph, the selected order marked by a
 * larger glyph and a ring, and the ground track of the selected satellite over its next hours. The
 * order table is the keyboard path; the caption below is the map's text description.
 */
export function WorldMap() {
  const orders = useOrders();
  const { selectedOrderId, selectedSatId } = useSelection();
  const { picking, marker } = usePick();
  const track = useGroundTrack(selectedSatId);

  const list = orders.data?.orders;
  const targets = useMemo(
    () =>
      (list ?? []).flatMap((order) => {
        const at = project(order.lon, order.lat);
        return at ? [{ order, x: at[0], y: at[1] }] : [];
      }),
    [list],
  );
  const segments = useMemo(
    () =>
      splitAtAntimeridian(track.data ?? []).map((seg) =>
        seg.map((p) => project(p.lon, p.lat)).filter((p): p is [number, number] => p !== null),
      ),
    [track.data],
  );
  const trackPaths = segments.filter((seg) => seg.length > 1).map((seg) => "M" + seg.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L"));
  const trackStart = segments[0]?.[0];

  const selected = targets.find((t) => t.order.id === selectedOrderId)?.order;
  const caption = describe({
    loading: orders.isPending,
    failed: orders.isError,
    statuses: (list ?? []).map((o) => o.status),
    selected: selected ? `${selected.name}, ${statusLabel(selected.status, selected.reason?.code)}${selected.assignment ? `, ${selected.assignment.satId}` : ""}` : null,
    satId: selectedSatId,
    picking,
    marker,
    trackState: selectedSatId ? (track.isError ? "failed" : track.isPending ? "loading" : "shown") : "none",
  });

  const markerAt = marker ? project(marker.lon, marker.lat) : null;

  // In pick mode a click anywhere on the globe chooses the check point; a click off the globe
  // is ignored and the mode stays on.
  function onMapClick(event: MouseEvent<SVGSVGElement>) {
    if (!picking) return;
    const box = event.currentTarget.getBoundingClientRect();
    if (box.width === 0 || box.height === 0) return;
    const x = ((event.clientX - box.left) / box.width) * W;
    const y = ((event.clientY - box.top) / box.height) * H;
    const at = projection.invert?.([x, y]);
    if (!at || !Number.isFinite(at[0]) || !Number.isFinite(at[1])) return;
    // The inverse is only meaningful on the globe: a point that does not project back to the click
    // lies off the edge.
    const back = projection(at);
    if (!back || Math.hypot(back[0] - x, back[1] - y) > 0.5 || Math.abs(at[0]) > 180 || Math.abs(at[1]) > 90) return;
    pickPoint(at[1], at[0]);
  }

  const ordered = [...targets.filter((t) => t.order.id !== selectedOrderId), ...targets.filter((t) => t.order.id === selectedOrderId)];

  return (
    <figure className="m-0 flex flex-col gap-2">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Map of order targets"
        aria-describedby="map-summary"
        data-picking={picking || undefined}
        onClick={onMapClick}
        className={cn("block h-auto w-full", picking && "cursor-crosshair")}
      >
        <path d={SPHERE_PATH} fill="var(--surface)" stroke="var(--border)" />
        <path d={LAND_PATH} fill="var(--map-land)" />
        {trackPaths.map((d, i) => (
          <path key={i} d={d} data-track-segment fill="none" stroke="var(--text)" strokeWidth="1.25" strokeLinejoin="round" />
        ))}
        {trackStart && selectedSatId && (
          <g data-testid="track-label" transform={`translate(${trackStart[0]} ${trackStart[1]})`}>
            <circle r="3" fill="var(--text)" />
            <text
              x={trackStart[0] > W - 70 ? -7 : 7}
              y="4"
              textAnchor={trackStart[0] > W - 70 ? "end" : "start"}
              fill="var(--text)"
              stroke="var(--surface)"
              strokeWidth="3"
              paintOrder="stroke"
              style={{ fontSize: "var(--fs-small)", fontWeight: 500 }}
            >
              {selectedSatId}
            </text>
          </g>
        )}
        {ordered.map(({ order, x, y }) => {
          const isSelected = order.id === selectedOrderId;
          const scale = (GLYPH_PX / 12) * (isSelected ? SELECTED_SCALE : 1);
          return (
            <g
              key={order.id}
              data-target={order.id}
              data-glyph={STATUS[order.status].glyph}
              data-selected={isSelected || undefined}
              transform={`translate(${x} ${y})`}
              onClick={() => {
                if (!picking) selectOrder(order.id, order.assignment?.satId ?? null);
              }}
              className={picking ? undefined : "cursor-pointer"}
            >
              <title>{`${order.name} (${order.id}): ${statusLabel(order.status, order.reason?.code)}`}</title>
              <circle r={HIT_R} fill="transparent" />
              {isSelected && <circle r={(GLYPH_PX * SELECTED_SCALE) / 2 + 3} fill="var(--surface)" stroke="var(--text)" strokeWidth="1.5" />}
              <g transform={`scale(${scale}) translate(-6 -6)`}>
                <StatusGlyph status={order.status} />
              </g>
            </g>
          );
        })}
        {markerAt && (
          <g data-pick-marker transform={`translate(${markerAt[0]} ${markerAt[1]})`} pointerEvents="none">
            <path d="M-7 0H7M0 -7V7" stroke="var(--surface)" strokeWidth="5" strokeLinecap="round" />
            <path d="M-7 0H7M0 -7V7" stroke="var(--text)" strokeWidth="2" strokeLinecap="round" />
          </g>
        )}
      </svg>
      <figcaption id="map-summary" className="text-muted">
        {caption}
      </figcaption>
    </figure>
  );
}

function describe(a: {
  loading: boolean;
  failed: boolean;
  statuses: (keyof typeof STATUS)[];
  selected: string | null;
  satId: string | null;
  picking: boolean;
  marker: { lat: number; lon: number } | null;
  trackState: "none" | "loading" | "failed" | "shown";
}): string {
  if (a.loading) return "Loading order targets.";
  if (a.failed) return "The order targets could not be loaded.";
  const counts = STATUS_ORDER.flatMap((s) => {
    const n = a.statuses.filter((x) => x === s).length;
    return n > 0 ? [`${n} ${STATUS[s].label}`] : [];
  });
  const total = a.statuses.length;
  const parts = [
    total === 0 ? "No targets yet." : `${total} ${total === 1 ? "target" : "targets"}: ${counts.join(", ")}.`,
  ];
  if (a.selected) parts.push(`Selected: ${a.selected}.`);
  if (a.trackState === "shown") parts.push(`Ground track of ${a.satId} for the next ${TRACK_HOURS} hours.`);
  else if (a.trackState === "loading") parts.push(`Loading the ground track of ${a.satId}.`);
  else if (a.trackState === "failed") parts.push(`The ground track of ${a.satId} could not be loaded.`);
  else parts.push("Select a satellite row in the timeline, or an order that is placed, to draw its ground track.");
  if (a.marker) parts.push(`Check point: ${a.marker.lat.toFixed(2)}, ${a.marker.lon.toFixed(2)}.`);
  if (a.picking) parts.push("Pick mode is on: click the map to choose the check point.");
  return parts.join(" ");
}
