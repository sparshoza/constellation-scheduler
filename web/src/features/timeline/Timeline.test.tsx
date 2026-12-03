import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { OrderFieldsFragment } from "@/gql/graphql";
import { getSelection, selectOrder } from "@/state/selection";
import { fleet, scheduledOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { stubGraphql } from "@/test/stubFetch";
import { Timeline } from "./Timeline";

function placedAt(id: string, name: string, satId: string, start: string): OrderFieldsFragment {
  const end = new Date(Date.parse(start) + 15_000).toISOString();
  return {
    ...scheduledOrder,
    id,
    name,
    assignment: { orderId: id, opportunityId: `opp-${id}`, satId, start, end, offNadirDeg: 10 },
  };
}

// Now is Fri 2026-12-04 00:30 UTC, so the horizon runs from Fri 00:00 to Mon 00:00.
const early = placedAt("ord-a", "Order A", "SAT-01", "2026-12-04T02:00:00Z"); // hour 2
const late = placedAt("ord-b", "Order B", "SAT-02", "2026-12-05T16:00:00Z"); // hour 40

const range = () => screen.getByTestId("timeline-range").textContent;
const bars = () => [...document.querySelectorAll("[data-bar]")].map((g) => (g as SVGGElement).dataset.bar);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-04T00:30:00Z"));
  // jsdom lays nothing out; give the timeline 1056 px (56 px of labels, 1000 px of plot).
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1056);
  stubGraphql({ Orders: { orders: [early, late] }, Fleet: { fleet } });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function renderTimeline() {
  renderWithClient(<Timeline />);
  return screen.findByRole("group", { name: /Collections/ });
}

describe("Timeline view", () => {
  it("opens on the whole 72 h horizon with every bar, titled by name and id", async () => {
    await renderTimeline();
    expect(range()).toBe("Fri 00:00 to Mon 00:00 UTC (72 h)");
    expect(bars()).toEqual(["ord-a", "ord-b"]);
    expect(screen.getByText("Order A (ord-a), Scheduled on SAT-01 at Fri 02:00 UTC")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Zoom out" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Earlier" })).toBeDisabled();
  });

  it("zooms with the buttons and with + and -", async () => {
    const svg = await renderTimeline();
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(range()).toBe("Fri 12:00 to Sun 12:00 UTC (48 h)");
    expect(bars()).toEqual(["ord-b"]);

    fireEvent.keyDown(svg, { key: "+" });
    expect(range()).toBe("Sat 00:00 to Sun 00:00 UTC (24 h)");
    fireEvent.keyDown(svg, { key: "-" });
    expect(range()).toBe("Fri 12:00 to Sun 12:00 UTC (48 h)");
  });

  it("pans by whole hours with the buttons, [ and ], and Shift+arrows, inside the horizon", async () => {
    const svg = await renderTimeline();
    fireEvent.click(screen.getByRole("button", { name: "Zoom in" })); // 48 h from Fri 12:00
    fireEvent.keyDown(svg, { key: "]" });
    expect(range()).toBe("Fri 16:00 to Sun 16:00 UTC (48 h)");
    fireEvent.keyDown(svg, { key: "]" });
    expect(range()).toBe("Fri 20:00 to Sun 20:00 UTC (48 h)");
    fireEvent.click(screen.getByRole("button", { name: "Later" }));
    expect(range()).toBe("Sat 00:00 to Mon 00:00 UTC (48 h)");
    expect(screen.getByRole("button", { name: "Later" })).toBeDisabled();

    fireEvent.keyDown(svg, { key: "ArrowLeft", shiftKey: true });
    expect(range()).toBe("Fri 20:00 to Sun 20:00 UTC (48 h)");
    fireEvent.keyDown(svg, { key: "[" });
    fireEvent.click(screen.getByRole("button", { name: "Earlier" }));
    expect(range()).toBe("Fri 12:00 to Sun 12:00 UTC (48 h)");
    // Plain arrows still move the selection.
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(getSelection().selectedOrderId).toBe("ord-b");
  });

  it("pans to a selected order that is off view", async () => {
    await renderTimeline();
    for (let i = 0; i < 4; i++) fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(range()).toBe("Sat 09:00 to Sat 15:00 UTC (6 h)");
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeDisabled();

    act(() => selectOrder("ord-a", "SAT-01"));
    expect(range()).toBe("Fri 00:00 to Fri 06:00 UTC (6 h)");
    expect(bars()).toEqual(["ord-a"]);
  });

  it("names every bar for assistive tech and announces the selection the arrow keys make", async () => {
    const svg = await renderTimeline();
    expect(screen.getByRole("img", { name: "Order A (ord-a), Scheduled on SAT-01 at Fri 02:00 UTC" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Order B (ord-b), Scheduled on SAT-02 at Sat 16:00 UTC" })).toBeInTheDocument();
    fireEvent.keyDown(svg, { key: "ArrowRight" });
    expect(getSelection().selectedOrderId).toBe("ord-a");
    expect(screen.getByTestId("timeline-selection")).toHaveTextContent("Selected: Order A (ord-a), Scheduled on SAT-01 at Fri 02:00 UTC");
  });
});

