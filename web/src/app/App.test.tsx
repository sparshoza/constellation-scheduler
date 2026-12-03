import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { bumpedOrder, fleet, scheduledOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { stubGraphql } from "@/test/stubFetch";
import { App } from "./App";

const shell = {
  sandbox: { id: "sb-1", expiresAt: "2026-12-04T12:00:00+00:00", createdFresh: true },
  orbitSnapshot: {
    source: "celestrak",
    fetchedAt: "2026-12-03T06:10:00+00:00",
    epochMin: "2026-12-02T21:14:00+00:00",
    epochMax: "2026-12-03T06:00:20+00:00",
  },
  compare: null,
};

afterEach(() => vi.unstubAllGlobals());

it("shows the product, the orbit epoch and honest empty states before the first run", async () => {
  stubGraphql({ Shell: shell, Orders: { orders: [] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  renderWithClient(<App />);

  expect(screen.getByRole("heading", { level: 1, name: "Constellation Scheduler" })).toBeInTheDocument();
  expect(screen.getByText("Synthetic orders on real public orbits")).toBeInTheDocument();
  expect(await screen.findByText("2026-12-03 06:00 UTC")).toBeInTheDocument();
  expect(screen.getByText(/Orbits from CelesTrak, epoch/)).toBeInTheDocument();
  expect(screen.getByText(/No schedule yet/)).toBeInTheDocument();
  expect(await screen.findByText("No collections planned yet. Press Schedule to place the orders.")).toBeInTheDocument();
  for (const name of ["Map", "Timeline", "Order detail", "Orders", "Capacity", "CP-SAT against greedy"]) {
    expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
  }
  expect(screen.getByRole("button", { name: "Schedule" })).toBeEnabled();
});

it("lists placed orders by SAT-NN and keeps orbit names out of everything but the order detail", async () => {
  const compare = {
    cpsat: { value: 654, scheduledCount: 164, solveMs: 800, status: "OPTIMAL" },
    greedy: null,
  };
  stubGraphql({ Shell: { ...shell, compare }, Orders: { orders: [scheduledOrder, bumpedOrder] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  const { container } = renderWithClient(<App />);

  const table = await screen.findByRole("table", { name: "Orders" });
  expect(table).toHaveTextContent("SAT-02");
  expect(table).toHaveTextContent(scheduledOrder.reason?.text ?? "");
  expect(screen.getByText("Bumped", { selector: "[data-status-label]" })).toBeInTheDocument();
  expect(screen.getByText("Greedy").parentElement).toHaveTextContent("not run");
  // No order is selected, so no orbit name or NORAD id may appear anywhere on the page.
  expect(container.innerHTML).not.toMatch(/TEST ORBIT|9000[12]/);
});
