import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { bumpedOrder, fleet, scheduledOrder, submittedOrder } from "@/test/fixtures";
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

/** Pretend the window is `width` px wide for every (min-width: N px) query. */
function stubWidth(width: number) {
  vi.stubGlobal("matchMedia", (query: string) => {
    const min = Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? 0);
    return { matches: width >= min, media: query, addEventListener: () => {}, removeEventListener: () => {} };
  });
}

const compare = {
  cpsat: { value: 654, scheduledCount: 164, solveMs: 800, status: "OPTIMAL" },
  greedy: { value: 571, scheduledCount: 150, solveMs: 20, status: "FEASIBLE" },
};

it("keys the map by symbol and the timeline by bar, once each, with Bumped named", async () => {
  stubWidth(1440);
  stubGraphql({ Shell: shell, Orders: { orders: [] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  renderWithClient(<App />);
  const symbols = screen.getByRole("list", { name: "Map symbol key" });
  expect(symbols).toHaveTextContent("Rejected or bumped");
  const bars = screen.getByRole("list", { name: "Timeline bar key" });
  expect(bars).toHaveTextContent("Moved");
  expect(screen.getByText("Rejected and bumped orders hold no slot.")).toBeInTheDocument();
  expect(screen.getAllByRole("list", { name: /key$/ })).toHaveLength(2);
});

it("shows the full workspace at 768 px", async () => {
  stubWidth(768);
  stubGraphql({ Shell: shell, Orders: { orders: [] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  renderWithClient(<App />);
  expect(screen.getByRole("button", { name: "Schedule" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 2, name: "Timeline" })).toBeInTheDocument();
});

it("below 768 px shows a read-only summary: the comparison, counts by status and every reason", async () => {
  stubWidth(375);
  stubGraphql({
    Shell: { ...shell, compare },
    Orders: { orders: [scheduledOrder, bumpedOrder, submittedOrder] },
    Fleet: { fleet },
  });
  const { container } = renderWithClient(<App />);

  expect(screen.getByRole("heading", { level: 1, name: "Constellation Scheduler" })).toBeInTheDocument();
  expect(screen.getByText(/read-only summary/)).toBeInTheDocument();
  expect(await screen.findByText("CP-SAT against greedy: +83 value, +14 orders.")).toBeInTheDocument();

  const counts = await screen.findByRole("list", { name: "Orders by status" });
  expect(counts).toHaveTextContent("Scheduled1");
  expect(counts).toHaveTextContent("Bumped1");
  expect(counts).toHaveTextContent("Submitted1");

  const list = screen.getByRole("list", { name: "Orders with reasons" });
  expect(list.querySelectorAll("li")).toHaveLength(3);
  expect(list).toHaveTextContent(scheduledOrder.reason?.text ?? "");
  expect(list).toHaveTextContent(bumpedOrder.reason?.text ?? "");
  expect(list).toHaveTextContent("ord-2");

  // Read-only: no actions, no map, no timeline, no form, and no orbit names.
  expect(screen.queryAllByRole("button")).toHaveLength(0);
  expect(screen.queryByRole("img", { name: "Map of order targets" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: /Collections/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(container.innerHTML).not.toMatch(/TEST ORBIT|9000[12]/);
});

it("the summary's empty states point to the wider screen, not to buttons it does not have", async () => {
  stubWidth(375);
  stubGraphql({ Shell: shell, Orders: { orders: [] }, Fleet: { fleet } });
  renderWithClient(<App />);
  expect(await screen.findByText("No schedule has run in this sandbox yet. Open the page on a wider screen to run one.")).toBeInTheDocument();
  expect(await screen.findByText("No orders in this sandbox yet.")).toBeInTheDocument();
  expect(screen.queryByText(/Press/)).not.toBeInTheDocument();
});

