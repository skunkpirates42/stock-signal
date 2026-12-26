// @vitest-environment jsdom

import { useState, useTransition } from "react";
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
    expect(screen.getByRole("button", { name: "Explain with AI" })).toHaveProperty(
      "disabled",
      false,
    );
  });

  it("does not hold back a page or list opened while the provider is still answering", async () => {
    // Next opens a link and a filtered list inside a transition, like this.
    function Navigation() {
      const [page, setPage] = useState("signals");
      const [, startTransition] = useTransition();
      return <button onClick={() => startTransition(() => setPage("positions"))}>{page}</button>;
    }
    render(<Navigation />);
    let answer: (result: ExplainResult) => void = () => {};
    explainSignal.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await explain();
    expect(screen.getByRole("button", { name: "Explaining…" })).toHaveProperty("disabled", true);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "signals" })));
    expect(screen.getByRole("button", { name: "positions" })).toBeDefined();
    await act(async () =>
      answer({ id: 7, reasoning: "Paid text.", synthesis_source: "groq:model", cached: false }),
    );
    expect(screen.getByText("Paid text.")).toBeDefined();
  });

  it("shows a paid explanation in a row that was reopened before the answer came", async () => {
    cleanup();
    const row = (reasoning: string, source: string) => (
      <SignalReasoning signalId={7} reasoning={reasoning} synthesisSource={source} />
    );
    const view = render(row("Recorded text.", "template"));
    // The answer reached the row that was closed; this one only gets the refreshed journal.
    view.rerender(row("Paid text.", "groq:model"));
    expect(screen.getByText("Paid text.")).toBeDefined();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
