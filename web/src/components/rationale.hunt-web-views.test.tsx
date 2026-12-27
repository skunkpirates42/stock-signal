// @vitest-environment jsdom

import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Signal } from "@/lib/types";
import SignalRow from "./SignalRow";

vi.mock("next/navigation", () => ({ useRouter: () => ({}) }));
vi.mock("@/lib/actions", () => ({ explainSignal: vi.fn() }));

afterEach(cleanup);

const signal: Signal = {
  id: 7,
  ticker: "SPY",
  direction: "WAIT",
  confidence: 0,
  entry: 100,
  stop: null,
  target: null,
  rr: null,
  bar_timestamp: "2026-06-10T14:00:00Z",
  created_at: "2026-06-10T14:00:00Z",
  regime: null,
  source: "live",
  synthesis_source: "template",
  reasoning: "Recorded text.",
  indicators_json: null,
};

function expandedRow(changes: Partial<Signal>) {
  return render(
    <SignalRow signal={{ ...signal, ...changes }} outcome={null} expanded onToggle={() => {}} />,
  ).container;
}

describe("rationale of a WAIT signal", () => {
  it("says that nobody voted when an indicator could not be computed", () => {
    const { textContent } = expandedRow({
      indicators_json: JSON.stringify({
        votes: {},
        values: { close: 100, vwap: null, volume_ratio: 0.5 },
        tally: { bull: 0, bear: 0, neutral: 6 },
        invalid: ["vwap"],
      }),
    });
    expect(textContent).toMatch(/no votes were cast.*vwap/i);
    expect(textContent).not.toContain("fell short");
    expect(textContent).not.toContain("volume modifier");
    expect(textContent).not.toContain("0 bull");
  });

  it("does not invent a vote count or a reason when no votes were recorded", () => {
    const { textContent } = expandedRow({ indicators_json: null });
    expect(textContent).not.toContain("0 bull");
    expect(textContent).not.toContain("fell short");
  });

  it("still blames weak agreement when the votes are split", () => {
    const { textContent } = expandedRow({
      indicators_json: JSON.stringify({ votes: { rsi: "bull", macd: "bear" }, values: {} }),
    });
    expect(textContent).toContain("1 bull / 1 bear / 0 neutral");
    expect(textContent).toContain("fell short");
  });
});
