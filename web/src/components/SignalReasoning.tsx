"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { explainSignal } from "@/lib/actions";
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
  const [text, setText] = useState(reasoning);
  const [source, setSource] = useState(synthesisSource);
  const [error, setError] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();

  const explained = hasLlmReasoning(source);

  function handleExplain() {
    setError(null);
    startTransition(async () => {
      try {
        const result = await explainSignal(signalId);
        setText(result.reasoning);
        setSource(result.synthesis_source);
        // Closing the row drops this state, so the list must carry the saved explanation.
        if (hasLlmReasoning(result.synthesis_source)) router.refresh();
        else if (result.synthesis_source === "template")
          setError("No AI provider is configured (LLM_PROVIDER=template).");
      } catch {
        // A production build replaces the message of a failed action with internal text.
        setError("Could not explain this signal: the API failed or did not answer. Try again.");
      }
    });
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
      {error && (
        <p className="rationale-explain-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
