import { expect, test } from "@playwright/test";

// Runs against the two local dev servers (Vite on 5173, Django on 8000) and a seeded dev database.
// A fresh browser context has no stored sandbox id, so the page starts a new sandbox.

test("schedule, read every reason, then add a rush order that moves or bumps work", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Constellation Scheduler" })).toBeVisible();
  await expect(page.getByText(/Orbits from CelesTrak, epoch \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC/)).toBeVisible();

  const table = page.getByRole("table", { name: "Orders" });
  const rows = table.locator("tbody tr");
  await expect(rows.first()).toBeVisible();

  await page.getByRole("button", { name: "Schedule", exact: true }).click();
  const result = page.getByRole("status", { name: "Action result" });
  await expect(result).toContainText("Scheduled: value");

  // Every order carries a reason from the API: its code on the row, its text in the reason cell.
  await expect(table.locator('tbody tr[data-reason-code=""]')).toHaveCount(0);
  const count = await rows.count();
  expect(count).toBeGreaterThan(0);
  const reasons = await table.locator("tbody tr td[data-reason]").allInnerTexts();
  expect(reasons).toHaveLength(count);
  for (const text of reasons) expect(text.trim().length).toBeGreaterThan(0);

  // Runs are at most one per 2 s per sandbox; wait that out so the rush order's run is accepted.
  await page.waitForTimeout(2500);
  await page.getByRole("button", { name: "Add rush order" }).click();
  await expect(result).toContainText("Schedule ran: value", { timeout: 60_000 });

  // The table refetches after the run; wait for the new statuses to arrive.
  const changed = table.locator("tbody [data-status-label]").filter({ hasText: /^(Moved|Bumped)$/ });
  await expect(changed.first()).toBeVisible();
});
