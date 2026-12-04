import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getPick, pickPoint } from "@/state/pick";
import { bumpedOrder, scheduledOrder, submittedOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { operations, stubGraphql } from "@/test/stubFetch";
import { DryRunForm } from "./DryRunForm";

const orders = [scheduledOrder, bumpedOrder, submittedOrder];
const assignment = {
  orderId: "ord-9",
  opportunityId: "opp-9",
  satId: "SAT-07",
  start: "2026-12-04T14:02:00+00:00",
  end: "2026-12-04T14:02:15+00:00",
  offNadirDeg: 11.6,
};
const answer = (over: Record<string, unknown>) => ({
  canWeTake: { verdict: "YES", assignment, moved: [], bumped: [], reason: { code: "SCHEDULED", text: "ok", facts: {} }, ...over },
});

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-04T10:30:00Z"));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const field = (name: RegExp | string) => screen.getByLabelText(name);
const type = (name: RegExp | string, value: string) => fireEvent.change(field(name), { target: { value } });
const submit = () => fireEvent.click(screen.getByRole("button", { name: "Check order" }));

function fillGood() {
  type("Latitude", "51.9");
  type("Longitude", "4.4");
}

describe("DryRunForm client validation", () => {
  it("shows a message beside each bad field and sends nothing", async () => {
    const mock = stubGraphql({ Orders: { orders }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    type("Latitude", "95");
    type("Longitude", "-200");
    type("Priority", "7");
    type(/Max off-nadir/, "75");
    submit();

    expect(await screen.findByText("Latitude must be between -90 and 90 degrees.")).toBeInTheDocument();
    expect(screen.getByText("Longitude must be between -180 and 180 degrees.")).toBeInTheDocument();
    expect(screen.getByText("Max off-nadir must be above 0 and at most 60 degrees.")).toBeInTheDocument();
    expect(field("Latitude")).toHaveAttribute("aria-invalid", "true");
    expect(field("Latitude")).toHaveAccessibleDescription("Latitude must be between -90 and 90 degrees.");
    expect(operations(mock)).not.toContain("CanWeTake");
  });

  it("shows the window messages, keyed to the window fields", () => {
    stubGraphql({ Orders: { orders }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    fillGood();
    type(/Window start/, "2026-12-04T12:00");
    type(/Window end/, "2026-12-04T11:00");
    submit();
    expect(within(field(/Window end/).closest("div") as HTMLElement).getByText("The window must end after it starts.")).toBeInTheDocument();
  });
});

describe("DryRunForm server errors", () => {
  it("maps a VALIDATION error onto the field it names", async () => {
    const mock = vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body)) as { query: string };
      const data = body.query.includes("query Orders") ? { orders } : null;
      const errors = data ? undefined : [{ message: "Longitude must be between -180 and 180 degrees.", extensions: { code: "VALIDATION", field: "lon" } }];
      return new Response(JSON.stringify({ data, errors }), { headers: { "X-Sandbox-Id": "sb-1" } });
    });
    vi.stubGlobal("fetch", mock);
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    const msg = await screen.findByText("Longitude must be between -180 and 180 degrees.");
    expect(msg).toBeInTheDocument();
    expect(field("Longitude")).toHaveAttribute("aria-invalid", "true");
    expect(field("Latitude")).not.toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("maps a camelCase field such as windowStart onto the window start input", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_u: RequestInfo | URL, init?: RequestInit) => {
        const body = JSON.parse(String(init?.body)) as { query: string };
        const isOrders = body.query.includes("query Orders");
        return new Response(
          JSON.stringify(
            isOrders
              ? { data: { orders } }
              : { data: null, errors: [{ message: "The window must start before 2026-12-07 10:30 UTC.", extensions: { code: "VALIDATION", field: "windowStart" } }] },
          ),
          { headers: { "X-Sandbox-Id": "sb-1" } },
        );
      }),
    );
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    await screen.findByText("The window must start before 2026-12-07 10:30 UTC.");
    expect(field(/Window start/)).toHaveAttribute("aria-invalid", "true");
  });

  it("shows other failures as one plain line", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 500 })));
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("The check did not run");
  });
});

describe("DryRunForm answers", () => {
  it("YES names the satellite, the UTC time and the off-nadir angle", async () => {
    stubGraphql({ Orders: { orders }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    const result = await screen.findByRole("status", { name: "Check result" });
    expect(result).toHaveTextContent("Yes");
    expect(result).toHaveTextContent("SAT-07");
    expect(result).toHaveTextContent("2026-12-04 14:02 UTC");
    expect(result).toHaveTextContent("12° off-nadir");
  });

  it("YES_WITH_MOVES lists the moved and bumped orders, naming those it knows", async () => {
    stubGraphql({
      Orders: { orders },
      CanWeTake: answer({ verdict: "YES_WITH_MOVES", moved: ["ord-1", "ord-404"], bumped: ["ord-2"] }),
    });
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    const result = await screen.findByRole("status", { name: "Check result" });
    expect(result).toHaveTextContent("Yes, if other orders move");
    expect(result).toHaveTextContent("SAT-07");
    const moved = within(result).getByRole("list", { name: "Would move" });
    expect(within(moved).getByText("Harbour survey (ord-1)")).toBeInTheDocument();
    expect(within(moved).getByText("ord-404")).toBeInTheDocument();
    const bumped = within(result).getByRole("list", { name: "Would be bumped" });
    expect(within(bumped).getByText("Delta crops (ord-2)")).toBeInTheDocument();
  });

  it("NO shows the reason text verbatim", async () => {
    const text = "Rejected: the target is in darkness at every collection slot in the window.";
    stubGraphql({
      Orders: { orders },
      CanWeTake: answer({ verdict: "NO", assignment: null, reason: { code: "REJECTED_DARK", text, facts: {} } }),
    });
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    const result = await screen.findByRole("status", { name: "Check result" });
    expect(result).toHaveTextContent("No");
    expect(within(result).getByText(text)).toBeInTheDocument();
  });

  it("says nothing was saved, before and after a check, and never refetches the plan or orders", async () => {
    const mock = stubGraphql({ Orders: { orders }, Plan: { plan: null }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    expect(screen.getByText("Nothing was saved. This is a check only.")).toBeInTheDocument();
    fillGood();
    submit();
    await screen.findByRole("status", { name: "Check result" });
    expect(screen.getByText("Nothing was saved. This is a check only.")).toBeInTheDocument();
    const ops = operations(mock);
    expect(ops.filter((o) => o === "CanWeTake")).toHaveLength(1);
    expect(ops.filter((o) => o === "Orders")).toHaveLength(1);
    expect(ops).not.toContain("Plan");
    expect(ops).not.toContain("SubmitOrder");
    expect(ops).not.toContain("RunSchedule");
  });

  it("sends the typed values as the order input, with the window as UTC", async () => {
    const mock = stubGraphql({ Orders: { orders }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    fillGood();
    type(/Window start/, "2026-12-04T12:00");
    type(/Window end/, "2026-12-04T20:00");
    type("Priority", "5");
    submit();
    await screen.findByRole("status", { name: "Check result" });
    const call = mock.mock.calls.map(([, init]) => JSON.parse(String(init?.body)) as { query: string; variables: { input: unknown } }).find((c) => c.query.includes("CanWeTake"));
    expect(call?.variables.input).toEqual({
      name: "Check",
      lat: 51.9,
      lon: 4.4,
      windowStart: "2026-12-04T12:00:00.000Z",
      windowEnd: "2026-12-04T20:00:00.000Z",
      priority: 5,
      maxOffNadir: 30,
    });
  });
});

describe("DryRunForm pick on map", () => {
  it("turns pick mode on and off with an explicit button", () => {
    stubGraphql({ Orders: { orders } });
    renderWithClient(<DryRunForm />);
    const button = screen.getByRole("button", { name: "Pick on map" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(getPick().picking).toBe(true);
    fireEvent.click(button);
    expect(getPick().picking).toBe(false);
  });

  it("fills latitude and longitude from a picked point and shows it as the map marker", async () => {
    stubGraphql({ Orders: { orders } });
    renderWithClient(<DryRunForm />);
    fireEvent.click(screen.getByRole("button", { name: "Pick on map" }));
    act(() => pickPoint(12.3456, -45.6789));
    await waitFor(() => expect(field("Latitude")).toHaveValue("12.35"));
    expect(field("Longitude")).toHaveValue("-45.68");
    expect(screen.getByRole("button", { name: "Pick on map" })).toHaveAttribute("aria-pressed", "false");
    expect(getPick().marker).toEqual({ lat: 12.35, lon: -45.68 });
  });

  it("leaves pick mode with Escape, from anywhere on the page", () => {
    stubGraphql({ Orders: { orders } });
    renderWithClient(<DryRunForm />);
    const button = screen.getByRole("button", { name: "Pick on map" });
    fireEvent.click(button);
    expect(screen.getByText("Click the map to choose the target, or press Escape to cancel.")).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(getPick().picking).toBe(false);
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(field("Latitude")).toHaveValue("");
  });
});

describe("DryRunForm focus and live regions", () => {
  it("moves focus to the first invalid field when a check is refused", () => {
    stubGraphql({ Orders: { orders }, CanWeTake: answer({}) });
    renderWithClient(<DryRunForm />);
    type("Latitude", "95");
    type("Longitude", "-200");
    submit();
    expect(field("Latitude")).toHaveFocus();
  });

  it("moves focus to the field a server validation error names", async () => {
    const mock = stubGraphql({ Orders: { orders } });
    mock.mockImplementation(async (_url: RequestInfo | URL, init?: RequestInit) => {
      const body = String(init?.body);
      if (body.includes("CanWeTake")) {
        return new Response(
          JSON.stringify({ data: null, errors: [{ message: "Window must end within the horizon.", extensions: { code: "VALIDATION", field: "windowEnd" } }] }),
          { headers: { "Content-Type": "application/json", "X-Sandbox-Id": "sb-1" } },
        );
      }
      return new Response(JSON.stringify({ data: { orders } }), { headers: { "Content-Type": "application/json", "X-Sandbox-Id": "sb-1" } });
    });
    renderWithClient(<DryRunForm />);
    fillGood();
    submit();
    await waitFor(() => expect(field("Window end (UTC)")).toHaveFocus());
  });

  it("keeps the result region on the page, empty, before any answer", () => {
    stubGraphql({ Orders: { orders } });
    renderWithClient(<DryRunForm />);
    expect(screen.getByRole("status", { name: "Check result" })).toBeEmptyDOMElement();
  });
});

describe("DryRunForm progress", () => {
  it("announces the check while it runs, then the answer", async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    stubGraphql({ Orders: { orders }, CanWeTake: async () => gate.then(() => answer({})) });
    renderWithClient(<DryRunForm />);
    const progress = screen.getByRole("status", { name: "Check progress" });
    expect(progress).toHaveTextContent("");
    fillGood();
    submit();
    await waitFor(() => expect(progress).toHaveTextContent("Checking the order against the current plan."));
    release();
    expect(await screen.findByRole("status", { name: "Check result" })).toHaveTextContent("Yes, there is room.");
    expect(progress).toHaveTextContent("");
  });
});
