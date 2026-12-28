import { test, expect } from "@playwright/test";
import { stubBackend } from "./fixtures";

test.describe("homepage layout", () => {
  for (const viewport of [
    { name: "desktop", width: 1440, height: 1000 },
    { name: "mobile", width: 400, height: 900 },
  ]) {
    test(`renders key sections in order with no horizontal scroll (${viewport.name})`, async ({
      page,
    }) => {
      await stubBackend(page);
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.goto("/");

      // Section order, top to bottom: the hero heading must precede
      // "How it works", whatever other headings a future change adds
      // between or around them (this checks relative order, not the full
      // heading inventory, so it isn't brittle to harmless additions).
      const allHeadingText = await page.evaluate(() =>
        Array.from(document.querySelectorAll("h1, h2")).map((el) => el.textContent?.trim() ?? "")
      );
      const heroIndex = allHeadingText.findIndex((t) => t.includes("Ask your local government"));
      const howItWorksIndex = allHeadingText.findIndex((t) => t === "How it works");
      expect(heroIndex).toBeGreaterThanOrEqual(0);
      expect(howItWorksIndex).toBeGreaterThan(heroIndex);

      await expect(page.getByRole("heading", { name: /ask your local government/i })).toBeVisible();
      await expect(page.getByText("What did the council decide about downtown parking?").first()).toBeVisible();
      await expect(page.getByRole("heading", { name: "How it works" })).toBeVisible();
      await expect(page.getByText("Civic Meetings", { exact: true }).last()).toBeVisible(); // footer wordmark

      // No horizontal scroll at this width.
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth
      );
      expect(overflow).toBeLessThanOrEqual(1);
    });
  }

  test("verbatim copy from the plan is present", async ({ page }) => {
    await stubBackend(page);
    await page.goto("/");

    await expect(page.getByRole("heading", { name: /Ask your local government meetings/ })).toBeVisible();
    await expect(page.getByText("anything.")).toBeVisible();
    await expect(
      page.getByText(/Civic Meetings searches transcribed city council/)
    ).toBeVisible();

    for (const chip of ["Affordable housing plan", "New park updates", "Flock camera contracts"]) {
      await expect(page.getByRole("button", { name: chip })).toBeVisible();
    }

    await expect(page.getByText("What did the council decide about downtown parking?").first()).toBeVisible();
    await expect(
      page.getByText(/voted 4-1 to approve a new two-hour parking limit/)
    ).toBeVisible();
    await expect(page.getByText(/We believe a two-hour limit will keep spaces/)).toBeVisible();
    await expect(page.getByText("Mayor Elena Rodriguez", { exact: false })).toBeVisible();
    await expect(
      page.getByText(/This plan strikes a good balance between accessibility/)
    ).toBeVisible();
    await expect(page.getByText("Councilmember James Patel", { exact: false })).toBeVisible();
    await expect(page.getByText("City Council Meeting (YouTube)")).toBeVisible();

    await expect(page.getByRole("heading", { name: "How it works" })).toBeVisible();
    await expect(page.getByText("From a question to the full context")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Search meetings" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Read sourced answers" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Jump to the exact moment" })).toBeVisible();
  });
});
