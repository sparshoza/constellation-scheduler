import { act, screen, waitFor } from "@testing-library/react";
import { rememberSandbox } from "@/api/sandbox";
import { afterEach, expect, it, vi } from "vitest";
import { bumpedOrder, fleet, scheduledOrder, submittedOrder, waitingOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { operations, stubGraphql } from "@/test/stubFetch";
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
  expect(symbols).toHaveTextContent("Submitted or waiting");
  const bars = screen.getByRole("list", { name: "Timeline bar key" });
  expect(bars).toHaveTextContent("Moved");
  expect(screen.getByText("Rejected and bumped orders hold no slot.")).toBeInTheDocument();
  expect(screen.getAllByRole("list", { name: /key$/ })).toHaveLength(2);
});

it("shows the full workspace from 480 px, so 200% zoom on a 1440 px window keeps the controls", async () => {
  stubWidth(480);
  stubGraphql({ Shell: shell, Orders: { orders: [] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  renderWithClient(<App />);
  expect(screen.getByRole("button", { name: "Schedule" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { level: 2, name: "Timeline" })).toBeInTheDocument();
});

it("below 480 px shows a summary: the comparison, counts by status and every reason", async () => {
  stubWidth(375);
  const mock = stubGraphql({
    Shell: { ...shell, compare },
    Orders: { orders: [scheduledOrder, bumpedOrder, submittedOrder, waitingOrder] },
    Fleet: { fleet },
  });
  const { container } = renderWithClient(<App />);

  expect(screen.getByRole("heading", { level: 1, name: "Constellation Scheduler" })).toBeInTheDocument();
  const intro = screen.getByText(/This is a summary of the plan/);
  expect(intro).toHaveTextContent("at least 480 pixels wide");
  expect(intro).toHaveTextContent("change the plan");
  expect(container.innerHTML).not.toMatch(/read-only/i);
  expect(await screen.findByText("CP-SAT against greedy: +83 value, +14 orders.")).toBeInTheDocument();

  const counts = await screen.findByRole("list", { name: "Orders by status" });
  expect(counts).toHaveTextContent("Scheduled1");
  expect(counts).toHaveTextContent("Bumped1");
  expect(counts).toHaveTextContent("Submitted1");
  expect(counts).toHaveTextContent("Waiting1");

  const list = screen.getByRole("list", { name: "Orders with reasons" });
  expect(list.querySelectorAll("li")).toHaveLength(4);
  expect(list).toHaveTextContent(waitingOrder.reason?.text ?? "");
  expect(list).toHaveTextContent(scheduledOrder.reason?.text ?? "");
  expect(list).toHaveTextContent(bumpedOrder.reason?.text ?? "");
  expect(list).toHaveTextContent("ord-2");

  // No actions, no map, no timeline, no form, and no orbit names. A plan exists, so no run.
  expect(screen.queryAllByRole("button")).toHaveLength(0);
  expect(screen.queryByRole("img", { name: "Map of order targets" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: /Collections/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(container.innerHTML).not.toMatch(/TEST ORBIT|9000[12]/);
  expect(operations(mock)).not.toContain("RunSchedule");
});

it("on a phone with no plan yet, runs one schedule on load and shows the plan it made", async () => {
  stubWidth(375);
  let ran = false;
  const mock = stubGraphql({
    Shell: () => ({ ...shell, compare: ran ? compare : null }),
    Orders: { orders: [scheduledOrder] },
    Fleet: { fleet },
    RunSchedule: () => {
      ran = true;
      return { runSchedule: { __typename: "Plan", id: "7", value: 654, solveMs: 800, summary: "" } };
    },
  });
  const first = renderWithClient(<App />);
  const status = screen.getByRole("status", { name: "First schedule" });
  await waitFor(() => expect(status).toHaveTextContent("Ran a first schedule: value 654, solved in 0.8 s."));
  expect(await screen.findByText("CP-SAT against greedy: +83 value, +14 orders.")).toBeInTheDocument();
  expect(operations(mock).filter((op) => op === "RunSchedule")).toHaveLength(1);

  // Once per page load: a remount (the window crossing the breakpoint and back) does not run again.
  first.unmount();
  ran = false;
  renderWithClient(<App />);
  await screen.findByText(/No schedule has run in this sandbox yet/);
  expect(operations(mock).filter((op) => op === "RunSchedule")).toHaveLength(1);
});

it("on a phone, a rate-limited first run says when the next can run and does not retry", async () => {
  stubWidth(375);
  const mock = stubGraphql({
    Shell: shell,
    Orders: { orders: [] },
    Fleet: { fleet },
    RunSchedule: { runSchedule: { __typename: "RateLimited", retryAfterSeconds: 1.2 } },
  });
  renderWithClient(<App />);
  const status = screen.getByRole("status", { name: "First schedule" });
  await waitFor(() => expect(status).toHaveTextContent("Schedule runs again in 2 s. Reload the page then to see a plan."));
  expect(await screen.findByText("No schedule has run in this sandbox yet.")).toBeInTheDocument();
  expect(await screen.findByText("No orders in this sandbox yet.")).toBeInTheDocument();
  expect(screen.queryByText(/Press/)).not.toBeInTheDocument();
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(operations(mock).filter((op) => op === "RunSchedule")).toHaveLength(1);
});

it("on a phone, says when the stored sandbox was replaced", async () => {
  stubWidth(375);
  stubGraphql({ Shell: { ...shell, compare }, Orders: { orders: [] }, Fleet: { fleet } });
  renderWithClient(<App />);
  act(() => rememberSandbox(new Headers({ "X-Sandbox-Id": "sb-new", "X-Sandbox-Created": "1" }), "sb-old"));
  expect(screen.getByText("Your previous sandbox is no longer available, so a fresh one was loaded.")).toBeInTheDocument();
});

it("says when the CP-SAT plan was too large for a live solve and is the greedy fallback", async () => {
  stubWidth(1440);
  const fallback = {
    cpsat: { value: 600, scheduledCount: 150, solveMs: 2300, status: "TOO_LARGE" },
    greedy: { value: 571, scheduledCount: 150, solveMs: 20, status: "FEASIBLE" },
  };
  stubGraphql({ Shell: { ...shell, compare: fallback }, Orders: { orders: [] }, Fleet: { fleet }, Capacity: { capacity: [] } });
  renderWithClient(<App />);
  expect(
    await screen.findByText("Too large for a live CP-SAT solve: this plan is the greedy fallback, topped up."),
  ).toBeInTheDocument();
  expect(screen.queryByText(/CP-SAT against greedy:/)).not.toBeInTheDocument();
});
