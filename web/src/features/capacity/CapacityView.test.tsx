import { screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderWithClient } from "@/test/render";
import { operations, stubGraphql } from "@/test/stubFetch";
import { CapacityView } from "./CapacityView";

const row = (satId: string, start: string, planned: number, limit: number) => ({ satId, start, end: start, planned, limit });
const capacity = [
  row("SAT-01", "2026-12-04T06:00:00+00:00", 6, 12),
  row("SAT-02", "2026-12-04T06:00:00+00:00", 3, 12),
  row("SAT-01", "2026-12-05T00:00:00+00:00", 0, 12),
  row("SAT-02", "2026-12-05T00:00:00+00:00", 12, 12),
];

afterEach(() => vi.unstubAllGlobals());

it("shows each satellite's percent full and free slots, and the fleet total per day", async () => {
  const mock = stubGraphql({ Capacity: { capacity } });
  const { container } = renderWithClient(<CapacityView />);
  const sats = await screen.findByRole("list", { name: "Capacity by satellite" });
  expect(within(sats).getByText("SAT-01").closest("li")).toHaveTextContent("25% full, 18 free");
  expect(within(sats).getByText("SAT-02").closest("li")).toHaveTextContent("63% full, 9 free");
  const days = screen.getByRole("list", { name: "Fleet capacity by day" });
  expect(within(days).getByText("Fri 4 Dec").closest("li")).toHaveTextContent("38% full, 15 free");
  expect(within(days).getByText("Sat 5 Dec").closest("li")).toHaveTextContent("50% full, 12 free");
  expect(screen.getByText("Free means free capacity, not guaranteed access over a given place.")).toBeInTheDocument();
  expect(operations(mock)).toEqual(["Capacity"]);
  expect(JSON.parse(String(mock.mock.calls.at(-1)?.[1]?.body)).variables).toEqual({ bucketHours: 6 });
  expect(container.innerHTML).not.toContain("\u2014");
});

it("says so when the capacity cannot be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 500 })));
  renderWithClient(<CapacityView />);
  expect(await screen.findByText("Capacity could not be loaded.")).toBeInTheDocument();
});
