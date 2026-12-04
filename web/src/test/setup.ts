import "@testing-library/jest-dom/vitest";
import { beforeEach } from "vitest";
import { resetClientStateForTests } from "@/api/client";
import { resetSandboxStateForTests } from "@/api/sandbox";
import { resetFirstRunForTests } from "@/features/summary/firstRun";
import { resetPickForTests } from "@/state/pick";
import { resetSelectionForTests } from "@/state/selection";

// Each test starts as a fresh page load: no stored id, no gate, no selection.
beforeEach(() => {
  localStorage.clear();
  resetSandboxStateForTests();
  resetClientStateForTests();
  resetSelectionForTests();
  resetPickForTests();
  resetFirstRunForTests();
});
