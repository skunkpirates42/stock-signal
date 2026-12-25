import { expect, test } from "./fixtures";

// An unusable cursor and an unknown address both end at the app's own not-found page. Next's
// built-in one repaints the page in the system colors and has no way on.
for (const path of ["/no-such-page", "/runs?cursor=bad!"]) {
  test(`${path} keeps the dashboard colors and offers a way on`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto(path);
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator("body")).toHaveCSS("background-color", "rgb(4, 6, 11)");
    await main.getByRole("link").click();
    await expect(page.getByText("Closed-trade net P&L", { exact: true })).toBeVisible();
  });
}

test("the dashboard text uses the bundled fonts", async ({ page }) => {
  await page.goto("/system");
  const loaded = await page.evaluate(async () => {
    await document.fonts.ready;
    return ["--font-display", "--font-sans", "--font-mono"].map((variable) => {
      const family = getComputedStyle(document.documentElement).getPropertyValue(variable);
      const name = family.split(",")[0].replaceAll(/["']/g, "").trim();
      return [...document.fonts].some(
        (face) => face.family.replaceAll(/["']/g, "") === name && face.status === "loaded",
      );
    });
  });
  expect(loaded).toEqual([true, true, true]);
});
