import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ConfidenceMeter from "./ConfidenceMeter";
import { CONFIDENCE_THRESHOLD } from "@/lib/indicators";
import { formatPercent } from "@/lib/format";
import type { Direction } from "@/lib/types";

const markupOf = (confidence: number, direction: Direction = "LONG") =>
  renderToStaticMarkup(createElement(ConfidenceMeter, { confidence, direction }));
const textOf = (confidence: number) =>
  markupOf(confidence)
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ");

describe("ConfidenceMeter", () => {
  it("names the value and the threshold in text, not only in the drawn marker", () => {
    expect(textOf(0.7)).toContain(`Confidence ${formatPercent(0.7)}`);
    expect(textOf(0.7)).toContain(`threshold ${formatPercent(CONFIDENCE_THRESHOLD)}`);
  });

  it("shows the threshold as cleared when thin volume lowered the confidence of a trade signal", () => {
    // Four of six votes clear the threshold; the volume modifier then takes 0.05 off.
    expect(markupOf(0.6167, "LONG")).toContain("meter-fill-cleared");
    expect(textOf(0.6167)).toContain("cleared by the votes");
    expect(markupOf(0.55, "WAIT")).not.toContain("meter-fill-cleared");
  });
});
