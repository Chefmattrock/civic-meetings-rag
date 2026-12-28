import { test, expect } from "@playwright/test";
import { stubBackend } from "./fixtures";

test.describe("primary navigation", () => {
  for (const link of [
    { name: "Features", path: "/features" },
    { name: "How it Works", path: "/how-it-works" },
    { name: "Cities", path: "/cities" },
    { name: "About", path: "/about" },
  ]) {
    test(`nav link "${link.name}" navigates to ${link.path}`, async ({ page }) => {
      await stubBackend(page);
      await page.goto("/");
      await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: link.name }).click();
      await expect(page).toHaveURL(new RegExp(`${link.path}$`));
      // No 404: the page renders its own h1.
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    });
  }

  test('"Get Started" navigates to /chat', async ({ page }) => {
    await stubBackend(page);
    await page.goto("/");
    await page.getByRole("link", { name: "Get Started" }).click();
    await expect(page).toHaveURL(/\/chat$/);
  });

  test("chat sidebar wordmark links back to the homepage", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/chat");
    await page.getByRole("link", { name: "Civic Meetings" }).click();
    await expect(page).toHaveURL(/\/$/);
  });
});
