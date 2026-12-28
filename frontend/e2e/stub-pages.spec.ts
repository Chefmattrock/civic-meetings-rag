import { test, expect } from "@playwright/test";
import { stubBackend } from "./fixtures";

// Phase 3 marker strings, asserted per the plan's Phase 3 acceptance.
test.describe("marketing stub pages", () => {
  test("Features mentions quotes and video timestamps", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/features");
    await expect(page.getByRole("heading", { name: "Features", level: 1 })).toBeVisible();
    await expect(page.getByText(/quotes/i).first()).toBeVisible();
    await expect(page.getByText(/timestamped video/i)).toBeVisible();
  });

  test("How it Works lists the three steps", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/how-it-works");
    await expect(page.getByRole("heading", { name: "How it Works", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: /Search meetings/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: /Read sourced answers/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: /Jump to the exact moment/ })).toBeVisible();
  });

  test("Cities describes coverage as whatever the instance has ingested", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/cities");
    const main = page.locator("main");
    await expect(page.getByRole("heading", { name: "Cities", level: 1 })).toBeVisible();
    await expect(main.getByText(/ingested/).first()).toBeVisible();
    await expect(main.getByText(/Massachusetts/).first()).toBeVisible();
  });

  test("About says coverage depends on what the operator has ingested", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/about");
    const main = page.locator("main");
    await expect(page.getByRole("heading", { name: "About", level: 1 })).toBeVisible();
    await expect(main.getByText(/open-source/).first()).toBeVisible();
    await expect(main.getByText(/operator has ingested/).first()).toBeVisible();
    // No state is named: an instance can cover any state.
    await expect(main.getByText(/Massachusetts/)).toHaveCount(0);
  });
});
