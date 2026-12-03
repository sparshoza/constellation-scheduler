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

  // The map renders with one target per order, and a text summary linked to it.
  const map = page.getByRole("img", { name: "Map of order targets" });
  await expect(map.locator("[data-target]")).toHaveCount(await rows.count());
  await expect(page.locator("#map-summary")).toContainText(/\d+ targets?:/);
  await expect(map).toHaveAttribute("aria-describedby", "map-summary");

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

  // The rush order has its own row with a reason, whatever the preset day.
  const rush = table.locator('tbody tr[data-order-id^="RUSH-"]');
  await expect(rush).toHaveCount(1);
  await expect(rush).not.toHaveAttribute("data-reason-code", "");

  // Every order id a reason quotes is an id shown in the table.
  const ids = new Set(await table.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => tr.getAttribute("data-order-id"))));
  const quoted = (await table.locator("tbody td[data-reason]").allInnerTexts()).flatMap((text) => text.match(/\b(?:ORD|RUSH)-\d+\b/g) ?? []);
  expect(quoted.length).toBeGreaterThan(0);
  for (const id of quoted) expect(ids.has(id)).toBe(true);
  await expect(table.getByText(quoted[0] ?? "", { exact: true }).first()).toBeVisible();
});

test("capacity shows by satellite, and a dry run answers without changing the table", async ({ page }) => {
  await page.goto("/");
  const table = page.getByRole("table", { name: "Orders" });
  await expect(table.locator("tbody tr").first()).toBeVisible();

  // Capacity: one meter per satellite, named SAT-NN only, and the note about free capacity.
  const sats = page.getByRole("list", { name: "Capacity by satellite" });
  await expect(sats.locator("[data-meter]").first()).toBeVisible();
  for (const name of await sats.locator("[data-meter] > span:first-child").allInnerTexts()) expect(name).toMatch(/^SAT-\d+$/);
  await expect(page.getByText("Free means free capacity, not guaranteed access over a given place.")).toBeVisible();

  const before = await table.locator("tbody").innerText();
  const count = await table.locator("tbody tr").count();

  await page.getByLabel("Latitude").fill("51.9");
  await page.getByLabel("Longitude").fill("4.4");
  await page.getByLabel("Priority").selectOption("5");
  await page.getByRole("button", { name: "Check order" }).click();
  const answer = page.getByRole("status", { name: "Check result" });
  await expect(answer).toBeVisible({ timeout: 30_000 });
  await expect(answer).toContainText(/^(Yes|No)/);
  await expect(page.getByText("Nothing was saved. This is a check only.")).toBeVisible();

  // Nothing changed: same rows, same text, and no extra order.
  expect(await table.locator("tbody tr").count()).toBe(count);
  expect(await table.locator("tbody").innerText()).toBe(before);

  // A bad value is caught before anything is sent.
  await page.getByLabel("Latitude").fill("95");
  await page.getByRole("button", { name: "Check order" }).click();
  await expect(page.getByText("Latitude must be between -90 and 90 degrees.")).toBeVisible();
});
