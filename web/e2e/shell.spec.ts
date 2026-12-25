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

test("every weight of the dashboard fonts loads", async ({ page }) => {
  await page.goto("/system");
  const statuses = await page.evaluate(async () => {
    const families = ["--font-display", "--font-sans", "--font-mono"].map((variable) => {
      const value = getComputedStyle(document.documentElement).getPropertyValue(variable);
      return value.split(",")[0].replaceAll(/["']/g, "").trim();
    });
    const faces = [...document.fonts];
    await Promise.allSettled(faces.map((face) => face.load()));
    return families.map((family) =>
      faces
        .filter((face) => face.family.replaceAll(/["']/g, "") === family)
        .map((face) => face.status),
    );
  });
  expect(statuses).toEqual([["loaded"], ["loaded"], ["loaded", "loaded", "loaded"]]);
});
