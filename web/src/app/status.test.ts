import { expect, it } from "vitest";
import { statusLabel } from "./status";

it("names an order still waiting past the plan horizon apart from one never run", () => {
  expect(statusLabel("SUBMITTED", null)).toBe("Submitted");
  expect(statusLabel("SUBMITTED", "PAST_HORIZON")).toBe("Waiting");
  expect(statusLabel("REJECTED", "BUMPED")).toBe("Bumped");
  expect(statusLabel("REJECTED", "REJECTED_TAKEN")).toBe("Rejected");
});
