import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { rememberSandbox } from "@/api/sandbox";
import { scheduledOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { operations, stubGraphql } from "@/test/stubFetch";
import { ActionBar } from "./ActionBar";

const plan = { runSchedule: { __typename: "Plan", id: "7", value: 642, solveMs: 1800, summary: "" } };
const rushOrder = { addRushOrder: { __typename: "Order", ...scheduledOrder, name: "Rush order R-1" } };

afterEach(() => vi.unstubAllGlobals());

function status() {
  return screen.getByRole("status", { name: "Action result" });
}

describe("ActionBar", () => {
  it("runs the schedule once and stays disabled until the run answers", async () => {
    let finish: (data: unknown) => void = () => {};
    const fetchMock = stubGraphql({ RunSchedule: () => plan });
    const real = fetchMock.getMockImplementation();
    if (!real) throw new Error("stub has no implementation");
    fetchMock.mockImplementationOnce(
      (url, init) => new Promise<Response>((resolve) => (finish = () => resolve(real(url, init)))),
    );
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    const pending = await screen.findByRole("button", { name: "Scheduling" });
    expect(pending).toBeDisabled();
    fireEvent.click(pending);
    expect(screen.getByRole("button", { name: "Add rush order" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reset" })).toBeDisabled();

    await act(async () => finish(undefined));
    await waitFor(() => expect(status()).toHaveTextContent("Scheduled: value 642, solved in 1.8 s."));
    expect(operations(fetchMock)).toEqual(["RunSchedule"]);
    expect(screen.getByRole("button", { name: "Schedule" })).toBeEnabled();
  });

  it("shows how long to wait when a run is rate limited", async () => {
    stubGraphql({ RunSchedule: { runSchedule: { __typename: "RateLimited", retryAfterSeconds: 1.2 } } });
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(status()).toHaveTextContent("Schedule runs again in 2 s."));
  });

  it("adds a rush order and then runs the schedule", async () => {
    const fetchMock = stubGraphql({ AddRushOrder: rushOrder, RunSchedule: plan });
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Add rush order" }));
    await waitFor(() =>
      expect(status()).toHaveTextContent("Rush order added: Rush order R-1. Schedule ran: value 642, solved in 1.8 s."),
    );
    expect(operations(fetchMock)).toEqual(["AddRushOrder", "RunSchedule"]);
  });

  it("says the rush order waits when the follow-up run is rate limited", async () => {
    stubGraphql({ AddRushOrder: rushOrder, RunSchedule: { runSchedule: { __typename: "RateLimited", retryAfterSeconds: 0.4 } } });
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Add rush order" }));
    await waitFor(() =>
      expect(status()).toHaveTextContent("Rush order added: Rush order R-1. Schedule runs again in 1 s; press Schedule then to place it."),
    );
  });

  it("shows the server's message and skips the run when no rush order fits", async () => {
    const message = "No rush window fits before this scenario ends. Reset the sandbox to load a fresh day.";
    const fetchMock = stubGraphql({
      AddRushOrder: { addRushOrder: { __typename: "ValidationError", field: "rush", message } },
      RunSchedule: plan,
    });
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Add rush order" }));
    await waitFor(() => expect(status()).toHaveTextContent(message));
    expect(operations(fetchMock)).toEqual(["AddRushOrder"]);
  });

  it("resets the sandbox", async () => {
    const fetchMock = stubGraphql({
      ResetSandbox: { resetSandbox: { id: "sb-1", expiresAt: "2026-12-04T18:00:00+00:00", createdFresh: false } },
    });
    renderWithClient(<ActionBar />);

    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(status()).toHaveTextContent("Sandbox reset to today's preset."));
    expect(operations(fetchMock)).toEqual(["ResetSandbox"]);
  });

  it("shows the renewal toast once, beside the last action result", async () => {
    stubGraphql({ RunSchedule: plan });
    renderWithClient(<ActionBar />);
    fireEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(status()).toHaveTextContent("Scheduled: value 642"));

    const created = new Headers({ "X-Sandbox-Id": "sb-new", "X-Sandbox-Created": "1" });
    act(() => rememberSandbox(created, "sb-old"));

    expect(screen.getAllByText("Your previous sandbox is no longer available, so a fresh one was loaded.")).toHaveLength(1);
    expect(status()).toHaveTextContent("Scheduled: value 642");

    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Your previous sandbox is no longer available, so a fresh one was loaded.")).not.toBeInTheDocument();
  });
});
