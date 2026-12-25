// @vitest-environment jsdom

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ExplainResult } from "@/lib/types";
import SignalReasoning from "./SignalReasoning";

const router = vi.hoisted(() => ({ refresh: vi.fn() }));
const explainSignal = vi.hoisted(() => vi.fn<(id: number) => Promise<ExplainResult>>());
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/actions", () => ({ explainSignal }));

beforeEach(() => {
  router.refresh.mockReset();
  explainSignal.mockReset();
  render(<SignalReasoning signalId={7} reasoning="Recorded text." synthesisSource="template" />);
});
afterEach(cleanup);

describe("AI explanation", () => {
  const explain = async () => {
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Explain with AI" })));
  };

  it("reloads the journal after a paid explanation, so that a reopened row still shows it", async () => {
    explainSignal.mockResolvedValue({
      id: 7,
      reasoning: "Paid text.",
      synthesis_source: "groq:model",
      cached: false,
    });
    await explain();
    expect(screen.getByText("Paid text.")).toBeDefined();
    expect(router.refresh).toHaveBeenCalledTimes(1);
  });

  it("says why nothing changed when the API has no AI provider", async () => {
    explainSignal.mockResolvedValue({
      id: 7,
      reasoning: "Recorded text.",
      synthesis_source: "template",
      cached: false,
    });
    await explain();
    expect(screen.getByRole("alert").textContent).toContain("No AI provider");
    expect(router.refresh).not.toHaveBeenCalled();
  });

  it("hides the internal text that a production build puts into a failed action", async () => {
    explainSignal.mockRejectedValue(new Error("Minified React error #441; visit react.dev"));
    await explain();
    expect(screen.getByRole("alert").textContent).toContain("Could not explain");
    expect(screen.getByRole("alert").textContent).not.toContain("React");
    expect(screen.getByText("Recorded text.")).toBeDefined();
  });
});
