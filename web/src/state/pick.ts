import { useSyncExternalStore } from "react";

// The "Pick on map" handshake between the dry-run form and the map. While picking, a map click
// chooses a point instead of selecting a target. The form shows its typed or picked point on the
// map as a marker.

export type Point = { lat: number; lon: number };
export type PickState = { picking: boolean; picked: (Point & { seq: number }) | null; marker: Point | null };

const EMPTY: PickState = { picking: false, picked: null, marker: null };
let state: PickState = EMPTY;
const listeners = new Set<() => void>();

function set(next: PickState): void {
  state = next;
  for (const listener of listeners) listener();
}

export function setPicking(picking: boolean): void {
  if (picking !== state.picking) set({ ...state, picking });
}

/** A map click while picking: hand the point to the form and leave pick mode. */
export function pickPoint(lat: number, lon: number): void {
  set({ ...state, picking: false, picked: { lat, lon, seq: (state.picked?.seq ?? 0) + 1 } });
}

export function setMarker(marker: Point | null): void {
  const same = marker === state.marker || (marker && state.marker && marker.lat === state.marker.lat && marker.lon === state.marker.lon);
  if (!same) set({ ...state, marker });
}

export function getPick(): PickState {
  return state;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function usePick(): PickState {
  return useSyncExternalStore(subscribe, getPick, getPick);
}

export function resetPickForTests(): void {
  state = EMPTY;
}
