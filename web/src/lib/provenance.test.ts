import { describe, expect, it } from "vitest";
import { PROVISIONAL_FLOOR, isProvisional, sampleWarning } from "@/lib/provenance";

describe("isProvisional", () => {
  it("is true below the project's evaluation floor", () => {
    expect(isProvisional(15)).toBe(true);
  });

  it("is false at the floor", () => {
    expect(isProvisional(PROVISIONAL_FLOOR)).toBe(false);
  });

  it("is false above the floor", () => {
    expect(isProvisional(150)).toBe(false);
  });
});

describe("sampleWarning", () => {
  it("claims only that this view has no closed live trades, which a date filter can cause", () => {
    const warning = sampleWarning("live", 0, 0);
    expect(warning).toBe(
      "No closed live trades in this view. The project's evaluation floor is 50 closed trades.",
    );
    expect(warning).not.toMatch(/\b0\b/);
  });

  it("counts a small live sample against the floor", () => {
    expect(sampleWarning("live", 12, 12)).toBe(
      "Provisional: only 12 closed trades. The project's evaluation floor is 50 closed trades — no conclusion should be drawn from this sample yet.",
    );
  });

  it("uses the singular for one closed trade", () => {
    expect(sampleWarning("live", 1, 1)).toMatch(/^Provisional: only 1 closed trade\. /);
  });

  it("has no warning for a live sample at the floor", () => {
    expect(sampleWarning("live", PROVISIONAL_FLOOR, PROVISIONAL_FLOOR)).toBeNull();
  });

  it("preserves uncertainty about trades with no recorded source", () => {
    const warning = sampleWarning("all", 5221, 0);
    expect(warning).toContain("None of these 5221 closed trades are recorded as live");
    expect(warning).toContain("Missing source data can combine live trades and multiple replays");
    expect(warning).not.toContain("trades are live");
  });

  it("counts only confirmed live trades in a blended view", () => {
    expect(sampleWarning("all", 60, 15)).toContain(
      "15 of these 60 closed trades are recorded as live",
    );
  });

  it("treats a blended view of live trades only like the live view", () => {
    expect(sampleWarning("all", 12, 12)).toBe(sampleWarning("live", 12, 12));
    expect(sampleWarning("all", PROVISIONAL_FLOOR, PROVISIONAL_FLOOR)).toBeNull();
  });

  it("has no warning for an empty blended view", () => {
    expect(sampleWarning("all", 0, 0)).toBeNull();
  });
});
