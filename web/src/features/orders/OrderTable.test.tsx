import { screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { bumpedOrder, scheduledOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { stubGraphql } from "@/test/stubFetch";
import { OrderTable } from "./OrderTable";

afterEach(() => vi.unstubAllGlobals());

it("shows each order's id beside its name, so reasons that quote an id can be traced", async () => {
  stubGraphql({ Orders: { orders: [scheduledOrder, bumpedOrder] } });
  renderWithClient(<OrderTable />);

  const table = await screen.findByRole("table", { name: "Orders" });
  const [, first, second] = within(table).getAllByRole("row");
  expect(first).toHaveTextContent("Harbour survey");
  expect(within(first as HTMLElement).getByText("ord-1")).toBeInTheDocument();
  expect(within(second as HTMLElement).getByText("ord-2")).toBeInTheDocument();
  // The reason stays exactly as the API sent it.
  expect(within(second as HTMLElement).getByText(bumpedOrder.reason?.text ?? "")).toBeInTheDocument();
});
