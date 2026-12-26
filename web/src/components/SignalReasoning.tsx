"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { explainSignal } from "@/lib/actions";
import type { ExplainResult } from "@/lib/types";
import { describeSynthesisSource, hasLlmReasoning } from "@/lib/synthesis";
import Button from "@/components/Button";

export interface SignalReasoningProps {
  signalId: number;
  reasoning: string | null;
  synthesisSource: string | null;
}

export default function SignalReasoning({
  signalId,
  reasoning,
  synthesisSource,
}: SignalReasoningProps) {
  const router = useRouter();
  const [answer, setAnswer] = useState<ExplainResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Not a transition: React holds back every navigation until a pending one ends, and the
  // provider can take a minute.
  const [isPending, setIsPending] = useState(false);

  // A row reopened while the provider was answering gets the text from the refreshed journal.
  const saved = hasLlmReasoning(synthesisSource);
  const text = answer && !saved ? answer.reasoning : reasoning;
  const source = answer && !saved ? answer.synthesis_source : synthesisSource;
  const explained = hasLlmReasoning(source);

  async function handleExplain() {
    setError(null);
    setIsPending(true);
    try {
      const result = await explainSignal(signalId);
      setAnswer(result);
      // Closing the row drops this state, so the list must carry the saved explanation.
      if (hasLlmReasoning(result.synthesis_source)) router.refresh();
      else if (result.synthesis_source === "template")
        setError("No AI provider is configured (LLM_PROVIDER=template).");
    } catch {
      // A production build replaces the message of a failed action with internal text.
      setError("Could not explain this signal: the API failed or did not answer. Try again.");
    } finally {
      setIsPending(false);
    }
  }

  return (
    <div className="rationale-reasoning">
      <p>{text ?? "No reasoning recorded for this signal."}</p>
      <p className="rationale-provenance">Source: {describeSynthesisSource(source)}</p>
      {!explained && (
        <Button inline onClick={handleExplain} disabled={isPending}>
          {isPending ? "Explaining…" : "Explain with AI"}
        </Button>
      )}
      {error && !explained && (
        <p className="rationale-explain-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
