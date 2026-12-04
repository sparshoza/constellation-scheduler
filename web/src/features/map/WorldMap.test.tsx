import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { STATUS } from "@/app/status";
import { getPick, setMarker, setPicking } from "@/state/pick";
import { getSelection, selectOrder, selectSat } from "@/state/selection";
import { bumpedOrder, fleet, scheduledOrder, submittedOrder } from "@/test/fixtures";
import { renderWithClient } from "@/test/render";
import { operations, stubGraphql } from "@/test/stubFetch";
import { WorldMap } from "./WorldMap";

// Now is Fri 2026-12-04 00:30 UTC; the track covers the next 6 h, from 00:30 to 06:30.
const track = (satId: string) => ({
  groundTracks: [
    {
      satId,
      points: [
        { t: 0, lat: 10, lon: 170 },
        { t: 60, lat: 11, lon: 179.5 },
        { t: 120, lat: 12, lon: -179.5 },
        { t: 180, lat: 13, lon: -170 },
      ],
    },
  ],
});

const movedOrder = { ...scheduledOrder, id: "ord-4", name: "Port watch", status: "MOVED" as const };
const orders = [scheduledOrder, bumpedOrder, submittedOrder, movedOrder];

let mock: ReturnType<typeof stubGraphql>;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-04T00:30:00Z"));
  mock = stubGraphql({
    Orders: { orders },
    Fleet: { fleet },
    GroundTracks: (v: Record<string, unknown>) => track((v.satIds as string[])[0] ?? ""),
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const target = (id: string) => document.querySelector<SVGGElement>(`[data-target="${id}"]`);

describe("WorldMap", () => {
  it("draws every order as a target whose shape comes from its status", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    expect(target("ord-1")?.dataset.glyph).toBe(STATUS.SCHEDULED.glyph);
    expect(target("ord-2")?.dataset.glyph).toBe(STATUS.REJECTED.glyph);
    expect(target("ord-3")?.dataset.glyph).toBe(STATUS.SUBMITTED.glyph);
    expect(target("ord-4")?.dataset.glyph).toBe(STATUS.MOVED.glyph);
    const glyphs = new Set([...document.querySelectorAll<SVGGElement>("[data-target]")].map((g) => g.dataset.glyph));
    expect(glyphs.size).toBe(4);
  });

  it("selects the order, and its satellite, when a target is clicked", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    fireEvent.click(target("ord-1") as SVGGElement);
    expect(getSelection()).toEqual({ selectedOrderId: "ord-1", selectedSatId: "SAT-02" });
    expect(target("ord-1")).toHaveAttribute("data-selected", "true");
    expect(target("ord-3")).not.toHaveAttribute("data-selected");
  });

  it("describes the map in text by count per status, and links it with aria-describedby", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    const map = screen.getByRole("img", { name: /map of order targets/i });
    const summary = document.getElementById(map.getAttribute("aria-describedby") ?? "");
    expect(summary).not.toBeNull();
    expect(summary).toHaveTextContent("4 targets");
    expect(summary).toHaveTextContent("1 Scheduled");
    expect(summary).toHaveTextContent("1 Moved");
    expect(summary).toHaveTextContent("1 Submitted");
    expect(summary).toHaveTextContent("1 Rejected");
    expect(summary?.textContent).not.toContain("\u2014");
  });

  it("names the selected order in the summary", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    fireEvent.click(target("ord-1") as SVGGElement);
    const map = screen.getByRole("img", { name: /map of order targets/i });
    const summary = document.getElementById(map.getAttribute("aria-describedby") ?? "");
    await waitFor(() => expect(summary).toHaveTextContent(/Selected: Harbour survey, Scheduled, SAT-02/));
  });

  it("draws no ground track until a satellite is selected", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    expect(document.querySelectorAll("[data-track-segment]")).toHaveLength(0);
    expect(operations(mock)).not.toContain("GroundTracks");
  });

  it("fetches the selected satellite's next 6 hours of track, at full contrast, split at the antimeridian", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    selectSat("SAT-02");
    await waitFor(() => expect(document.querySelectorAll("[data-track-segment]")).toHaveLength(2));
    const call = mock.mock.calls
      .map(([, init]) => JSON.parse(String(init?.body)) as { query: string; variables: Record<string, unknown> })
      .find((b) => b.query.includes("query GroundTracks"));
    expect(call?.variables).toMatchObject({
      satIds: ["SAT-02"],
      fromTime: "2026-12-04T00:30:00.000Z",
      toTime: "2026-12-04T06:30:00.000Z",
    });
    expect(screen.getByTestId("track-label")).toHaveTextContent("SAT-02");
    for (const path of document.querySelectorAll<SVGPathElement>("[data-track-segment]")) {
      expect(path.style.strokeOpacity).toBe("");
      expect(path.getAttribute("stroke-opacity")).toBeNull();
    }
    expect(screen.getByText(/Ground track of SAT-02 for the next 6 hours\./)).toBeInTheDocument();
  });

  it("never shows a real orbit name", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    selectOrder("ord-1", "SAT-02");
    await waitFor(() => expect(document.querySelectorAll("[data-track-segment]").length).toBeGreaterThan(0));
    const region = document.body.innerHTML;
    expect(region).not.toContain("TEST ORBIT");
    expect(region).not.toContain("90002");
    expect(within(document.body).queryByText(/NORAD/)).toBeNull();
  });
});

describe("WorldMap pick mode", () => {
  const svg = () => screen.getByRole("img", { name: /map of order targets/i });
  const mockBox = () =>
    vi.spyOn(svg(), "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, width: 960, height: 480, right: 960, bottom: 480, x: 0, y: 0, toJSON: () => ({}) });

  it("picks the clicked place instead of selecting a target, and leaves pick mode", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    mockBox();
    act(() => setPicking(true));
    fireEvent.click(target("ord-1") as SVGGElement, { clientX: 480, clientY: 240 });
    const { picked, picking } = getPick();
    expect(picking).toBe(false);
    expect(picked?.lat).toBeCloseTo(0, 0);
    expect(picked?.lon).toBeCloseTo(0, 0);
    expect(getSelection().selectedOrderId).toBeNull();
  });

  it("keeps waiting when the click lands outside the globe", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    mockBox();
    act(() => setPicking(true));
    fireEvent.click(svg(), { clientX: 2, clientY: 2 });
    expect(getPick().picked).toBeNull();
    expect(getPick().picking).toBe(true);
  });

  it("does not pick when pick mode is off, and a target click still selects", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    mockBox();
    fireEvent.click(target("ord-1") as SVGGElement, { clientX: 480, clientY: 240 });
    expect(getPick().picked).toBeNull();
    expect(getSelection().selectedOrderId).toBe("ord-1");
  });

  it("marks the form's point and says so in the summary", async () => {
    renderWithClient(<WorldMap />);
    await waitFor(() => expect(target("ord-1")).not.toBeNull());
    expect(document.querySelector("[data-pick-marker]")).toBeNull();
    act(() => setMarker({ lat: 10, lon: 20 }));
    expect(document.querySelector("[data-pick-marker]")).not.toBeNull();
    expect(document.getElementById("map-summary")).toHaveTextContent("Check point: 10.00, 20.00.");
  });
});
