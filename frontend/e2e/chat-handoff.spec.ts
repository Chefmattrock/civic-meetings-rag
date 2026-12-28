import { test, expect } from "@playwright/test";
import { stubBackend } from "./fixtures";

// Auto-submit contract (plan "Auto-submit contract"). Per the plan, these
// specs deliberately do NOT assert on a visible "/chat?q=" URL — router
// .replace("/chat") clears it immediately after dispatch, so asserting on
// it would be a race. Instead we assert the durable, observable signals:
// exactly one stream request carrying the question, the final URL, and the
// absence of a duplicate request on reload.

test.describe("homepage -> chat auto-submit handoff", () => {
  test("clicking an example chip submits once and lands on /chat", async ({ page }) => {
    const streamRequests = await stubBackend(page);
    await page.goto("/");

    await page.getByRole("button", { name: "Affordable housing plan" }).click();

    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByText("Affordable housing plan")).toBeVisible(); // optimistic user message
    await expect(page.getByText("Stubbed answer.")).toBeVisible();

    expect(streamRequests).toHaveLength(1);
    const body = JSON.parse(streamRequests[0].postData ?? "{}");
    expect(body.message).toBe("Affordable housing plan");
  });

  test("submitting the hero form submits once and lands on /chat", async ({ page }) => {
    const streamRequests = await stubBackend(page);
    await page.goto("/");

    await page
      .getByLabel("Ask a question about your local government meetings")
      .fill("What about parking downtown?");
    await page.getByRole("button", { name: "Ask" }).click();

    await expect(page).toHaveURL(/\/chat$/);
    expect(streamRequests).toHaveLength(1);
    const body = JSON.parse(streamRequests[0].postData ?? "{}");
    expect(body.message).toBe("What about parking downtown?");
  });

  test("reloading /chat after a handoff issues no further stream request", async ({ page }) => {
    const streamRequests = await stubBackend(page);
    await page.goto("/");
    await page.getByRole("button", { name: "New park updates" }).click();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(page.getByText("Stubbed answer.")).toBeVisible();

    streamRequests.length = 0;
    await page.reload();
    // Wait for network activity to settle (rather than a bare fixed sleep)
    // so a delayed/erroneous request has a real chance to show up before
    // we assert its absence.
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(150);
    expect(streamRequests).toHaveLength(0);
  });

  test("empty submit stays on the homepage and fires no request", async ({ page }) => {
    const streamRequests = await stubBackend(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Ask" }).click();
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(150);

    await expect(page).toHaveURL(/\/$/);
    expect(streamRequests).toHaveLength(0);
  });

  test("visiting /chat directly with no q shows the zero state and fires no request", async ({
    page,
  }) => {
    const streamRequests = await stubBackend(page);
    await page.goto("/chat");
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(150);

    await expect(page.getByRole("heading", { name: "Ask about local government meetings" })).toBeVisible();
    expect(streamRequests).toHaveLength(0);
  });
});
