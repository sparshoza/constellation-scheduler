import { expect, it } from "vitest";
import { cn } from "./utils";

it("keeps a text colour beside a type-scale size", () => {
  expect(cn("text-body", "text-on-primary")).toBe("text-body text-on-primary");
  expect(cn("text-small", "text-body")).toBe("text-body");
});
