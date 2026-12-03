import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { resetSandboxStateForTests } from "@/api/sandbox";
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

beforeEach(() => {
  localStorage.clear();
  resetSandboxStateForTests();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ data: shell }), { headers: { "X-Sandbox-Id": "sb-1" } })),
  );
});

afterEach(() => vi.unstubAllGlobals());

it("shows the product, the orbit epoch and an honest empty comparison", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );

  expect(screen.getByRole("heading", { level: 1, name: "Constellation Scheduler" })).toBeInTheDocument();
  expect(screen.getByText("synthetic orders on real public orbits")).toBeInTheDocument();
  expect(await screen.findByText("2026-12-03 06:00 UTC")).toBeInTheDocument();
  expect(screen.getByText(/No schedule yet/)).toBeInTheDocument();
  for (const name of ["Map", "Timeline", "Order detail", "Capacity", "CP-SAT against greedy"]) {
    expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
  }
  expect(screen.getByRole("button", { name: "Schedule" })).toBeEnabled();
});
