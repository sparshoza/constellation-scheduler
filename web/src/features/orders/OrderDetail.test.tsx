import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { OrderFieldsFragment } from "@/gql/graphql";
import { bumpedOrder, fleet, scheduledOrder, submittedOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { stubGraphql } from "@/test/stubFetch";
import { OrderDetail } from "./OrderDetail";

function detail(order: OrderFieldsFragment) {
  return { order: { ...order, opportunities: [], events: [] } };
}

afterEach(() => vi.unstubAllGlobals());

describe("OrderDetail", () => {
  it("shows the reason as sent, the status, and the assigned satellite's orbit", async () => {
    stubGraphql({ OrderDetail: detail(scheduledOrder), Fleet: { fleet } });
    renderWithClient(<OrderDetail orderId="ord-1" />);

    expect(await screen.findByRole("heading", { name: "Harbour survey" })).toBeInTheDocument();
    // Reasons name other orders by id, so the id shows beside the name.
    expect(screen.getByText("ord-1", { selector: "[data-order-id-label]" })).toBeInTheDocument();
    expect(screen.getByText("Scheduled on SAT-02 at 14:02 UTC, 12° off-nadir.")).toBeInTheDocument();
    expect(screen.getByText("Scheduled", { selector: "[data-status-label]" })).toBeInTheDocument();
    expect(await screen.findByText("orbit: TEST ORBIT B, NORAD 90002")).toBeInTheDocument();
    // The other satellite's orbit never shows.
    expect(screen.queryByText(/TEST ORBIT A/)).not.toBeInTheDocument();
  });

  it("labels an order bumped by its reason code and shows no orbit when it holds no slot", async () => {
    stubGraphql({ OrderDetail: detail(bumpedOrder), Fleet: { fleet } });
    renderWithClient(<OrderDetail orderId="ord-2" />);

    expect(await screen.findByText(bumpedOrder.reason?.text ?? "")).toBeInTheDocument();
    expect(screen.getByText("Bumped", { selector: "[data-status-label]" })).toBeInTheDocument();
    expect(screen.queryByText(/orbit:/)).not.toBeInTheDocument();
  });

  it("says plainly when an order has not been through a schedule run yet", async () => {
    stubGraphql({ OrderDetail: detail(submittedOrder), Fleet: { fleet } });
    renderWithClient(<OrderDetail orderId="ord-3" />);

    expect(await screen.findByText("Submitted", { selector: "[data-status-label]" })).toBeInTheDocument();
    expect(screen.getByText("No reason yet: this order has not been through a schedule run.")).toBeInTheDocument();
  });

  it("asks for a selection when no order is selected", () => {
    const fetchMock = stubGraphql({});
    renderWithClient(<OrderDetail orderId={null} />);

    expect(screen.getByText("Select an order in the timeline or the table to read where it landed and why.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
