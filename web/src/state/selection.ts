import { useSyncExternalStore } from "react";

// What the visitor has selected, shared by the timeline, the order table, the map and the detail
// rail: selecting in one selects everywhere.

export type Selection = { selectedOrderId: string | null; selectedSatId: string | null };

const EMPTY: Selection = { selectedOrderId: null, selectedSatId: null };
let state: Selection = EMPTY;
const listeners = new Set<() => void>();

function set(next: Selection): void {
  if (next.selectedOrderId === state.selectedOrderId && next.selectedSatId === state.selectedSatId) return;
  state = next;
  for (const listener of listeners) listener();
}

/** Select an order, and the satellite it is placed on if any. */
export function selectOrder(orderId: string | null, satId: string | null = null): void {
  set({ selectedOrderId: orderId, selectedSatId: orderId ? satId : state.selectedSatId });
}

/** Select a satellite on its own (its ground track on the map); clears the order selection. */
export function selectSat(satId: string | null): void {
  set({ selectedOrderId: null, selectedSatId: satId });
}

export function getSelection(): Selection {
  return state;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useSelection(): Selection {
  return useSyncExternalStore(subscribe, getSelection, getSelection);
}

export function resetSelectionForTests(): void {
  state = EMPTY;
}
