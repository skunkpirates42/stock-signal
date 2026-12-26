"use client";

import researchStyles from "@/styles/research.module.css";
import runsStyles from "@/styles/runs.module.css";

import { useState } from "react";
import { useRouteRefresh } from "@/hooks/useRouteRefresh";
import type { JobStatus } from "@/lib/jobs/contracts";
import { requestRunCancel } from "@/lib/runRequests";
import Button from "@/components/Button";

export default function JobActions({
  status,
  workerSilent = false,
}: {
  status: JobStatus;
  workerSilent?: boolean;
}) {
  const active = ["queued", "running", "cancel_requested"].includes(status.state);
  // Without a live worker the job store settles a repeated cancel itself.
  const cancellable =
    status.state === "queued" ||
    status.state === "running" ||
    (status.state === "cancel_requested" && workerSilent);
  const refresh = useRouteRefresh(active ? 3000 : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // The run ended or took the cancel after all, so a failed attempt no longer matters.
  if (error && !cancellable) setError("");

  async function cancel() {
    if (busy) return;
    setBusy(true);
    setError("");
    const outcome = await requestRunCancel(status.run_id);
    setBusy(false);
    if (outcome.ok) refresh();
    else setError(outcome.message);
  }

  return (
    <div className={runsStyles["run-actions"]}>
      {active && (
        <p className="note" aria-live="polite">
          Status refreshes every 3 seconds.
        </p>
      )}
      {cancellable && (
        <Button onClick={cancel} disabled={busy}>
          {busy ? "Cancelling…" : "Cancel run"}
        </Button>
      )}
      {error && (
        <p role="alert" className={researchStyles["research-warning"]}>
          {error}
        </p>
      )}
    </div>
  );
}
