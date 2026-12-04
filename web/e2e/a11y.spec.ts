import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

// WCAG 2.2 AA checks on the three states a visitor reaches: the page as loaded, the page after a
// schedule run, and the page with a dry-run answer on screen. Runs against the local dev servers.

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function settled(page: Page) {
  await expect(page.getByRole("table", { name: "Orders" }).locator("tbody tr").first()).toBeVisible();
  await expect(page.getByText(/^Loading/)).toHaveCount(0);
}

/** The outline style a located element shows, read in the page. */
const outlineOf = (locator: Locator) => locator.evaluate((el) => el.ownerDocument.defaultView?.getComputedStyle(el).outlineStyle);

/** How far the page scrolls sideways; 0 when everything fits. */
const sidewaysOverflow = (page: Page) => page.locator("html").evaluate((html) => html.scrollWidth - html.clientWidth);

async function violations(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  return result.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
  }));
}

test("no WCAG 2.2 AA violations when loaded, after Schedule, and with a dry-run answer", async ({ page }) => {
  await page.goto("/");
  await settled(page);
  expect(await violations(page), "loaded").toEqual([]);

  await page.getByRole("button", { name: "Schedule", exact: true }).click();
  await expect(page.getByRole("status", { name: "Action result" })).toContainText("Scheduled: value", { timeout: 60_000 });
  await settled(page);
  expect(await violations(page), "after Schedule").toEqual([]);

  await page.getByLabel("Latitude").fill("51.9");
  await page.getByLabel("Longitude").fill("4.4");
  await page.getByRole("button", { name: "Check order" }).click();
  await expect(page.getByRole("status", { name: "Check result" })).toBeVisible({ timeout: 30_000 });
  expect(await violations(page), "dry-run answer").toEqual([]);
});

test("keyboard reaches and works the action bar, the timeline, the table and the dry-run form", async ({ page }) => {
  await page.goto("/");
  await settled(page);

  // The first tab stop is Schedule, and it shows a focus ring.
  await page.keyboard.press("Tab");
  const schedule = page.getByRole("button", { name: "Schedule", exact: true });
  await expect(schedule).toBeFocused();
  expect(await outlineOf(schedule)).toBe("solid");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status", { name: "Action result" })).toContainText(/Scheduled: value|Schedule runs again/, {
    timeout: 60_000,
  });

  // Arrow keys on the timeline select a collection; the detail rail and the table follow.
  const timeline = page.getByRole("group", { name: /^Collections/ });
  await timeline.focus();
  expect(await outlineOf(timeline)).toBe("solid");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("timeline-selection")).toContainText("Selected: ");
  const selected = page.locator('tbody button[aria-pressed="true"]');
  await expect(selected).toHaveCount(1);
  await expect(page.locator("#order-title")).toHaveText((await selected.innerText()).trim());

  // A row's button selects with Enter.
  const third = page.locator("tbody tr").nth(2).getByRole("button");
  await third.focus();
  await page.keyboard.press("Enter");
  await expect(third).toHaveAttribute("aria-pressed", "true");

  // Pick mode turns on with the keyboard and Escape leaves it.
  const pick = page.getByRole("button", { name: "Pick on map" });
  await pick.focus();
  await page.keyboard.press("Space");
  await expect(pick).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(pick).toHaveAttribute("aria-pressed", "false");
});

for (const width of [1440, 1280, 1024, 768, 480]) {
  test(`the workspace fits ${width} px with no sideways scroll and no WCAG 2.2 AA violations`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await settled(page);
    await expect(page.getByRole("button", { name: "Schedule", exact: true })).toBeVisible();
    const overflow = await sidewaysOverflow(page);
    expect(overflow).toBeLessThanOrEqual(0);
    expect(await violations(page), `${width} px`).toEqual([]);
  });
}

test("below 480 px the page is a summary that runs a first schedule, fits and passes the same checks", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  // A fresh sandbox has no plan, so the phone runs one schedule on load.
  await expect(page.getByRole("status", { name: "First schedule" })).toContainText(/Ran a first schedule|Schedule runs again/, {
    timeout: 60_000,
  });
  await expect(page.getByText("CP-SAT against greedy:")).toBeVisible();
  await expect(page.locator('[data-status-label]').filter({ hasText: /^Scheduled$/ }).first()).toBeVisible();
  await expect(page.getByRole("list", { name: "Orders with reasons" }).locator("li").first()).toBeVisible();
  await expect(page.getByText(/^Loading/)).toHaveCount(0);
  await expect(page.getByText(/This is a summary of the plan/)).toBeVisible();
  await expect(page.getByRole("button")).toHaveCount(0);
  await expect(page.getByRole("img", { name: "Map of order targets" })).toHaveCount(0);
  const overflow = await sidewaysOverflow(page);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(await violations(page), "summary").toEqual([]);
});

for (const size of [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
]) {
  test(`the dry-run answer comes into view at ${size.width}x${size.height}, with an order selected`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/");
    await settled(page);
    await page.locator("tbody tr").first().getByRole("button").click();
    await expect(page.locator("#order-title")).toBeVisible();
    await page.getByLabel("Latitude").fill("51.9");
    await page.getByLabel("Longitude").fill("4.4");
    await page.getByRole("button", { name: "Check order" }).click();
    await expect(page.getByRole("status", { name: "Check result" })).toBeInViewport({ ratio: 1, timeout: 30_000 });
  });
}
