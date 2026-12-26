"use client";

import researchStyles from "@/styles/research.module.css";
import runsStyles from "@/styles/runs.module.css";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import type { ReplayCatalog } from "@/lib/jobs/contracts";
import { queueReplayRun } from "@/lib/runRequests";
import Button from "@/components/Button";

// Not crypto.randomUUID: browsers offer it only on localhost and https, and the form must still
// send its request elsewhere to be told that runs need a localhost address.
function newIdempotencyKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export default function RunForm({ catalog }: { catalog: ReplayCatalog }) {
  const router = useRouter();
  const datasets = catalog.datasets.filter((dataset) => dataset.available);
  const [datasetId, setDatasetId] = useState(datasets[0]?.id ?? "");
  const dataset = datasets.find((item) => item.id === datasetId);
  const [windowId, setWindowId] = useState(dataset?.windows[0]?.id ?? "");
  const [costId, setCostId] = useState(dataset?.cost_profile_ids[0] ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef<string | null>(null);
  const formOpen = useRef(false);
  const datasetSelect = useRef<HTMLSelectElement>(null);
  const windowSelect = useRef<HTMLSelectElement>(null);
  const costSelect = useRef<HTMLSelectElement>(null);

  // A browser restoring the page, or a quick user, can change the lists before React listens.
  // React keeps what they show, so take it over; otherwise another replay than shown is queued.
  useEffect(() => {
    const shown = datasets.find((item) => item.id === datasetSelect.current?.value);
    if (!shown) return;
    const shownWindow = windowSelect.current?.value;
    const shownCost = costSelect.current?.value;
    setDatasetId(shown.id);
    setWindowId(
      (shown.windows.find((item) => item.id === shownWindow) ?? shown.windows[0])?.id ?? "",
    );
    setCostId(
      shown.cost_profile_ids.find((id) => id === shownCost) ?? shown.cost_profile_ids[0] ?? "",
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only the first render can differ
  }, []);

  useEffect(() => {
    formOpen.current = true;
    return () => {
      formOpen.current = false;
    };
  }, []);

  function resetKey() {
    key.current = null;
    setError("");
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !dataset || !windowId || !costId) return;
    setBusy(true);
    setError("");
    key.current ??= newIdempotencyKey();
    const outcome = await queueReplayRun({
      strategy_id: catalog.strategy.id,
      dataset_id: datasetId,
      window_id: windowId,
      cost_profile_id: costId,
      idempotency_key: key.current,
    });
    // Checking a large dataset takes seconds. A user who went on to another page meanwhile must not
    // be pulled away from it; the run is in the history.
    if (!formOpen.current) return;
    setBusy(false);
    if (outcome.ok) {
      router.push(`/runs/${encodeURIComponent(outcome.runId)}`);
      return;
    }
    if (outcome.keyRejected) key.current = null;
    setError(outcome.message);
  }

  return (
    <form className={`card ${runsStyles["run-form"]}`} autoComplete="off" onSubmit={submit}>
      <h2>Approved historical replay</h2>
      <p className="card-note">
        The strategy is fixed. Choices below come from the local approved catalog. A worker must be
        running separately to complete a queued job.
      </p>
      <div className={runsStyles["run-fields"]}>
        <div>
          <label htmlFor="strategy">Strategy</label>
          <input id="strategy" value={catalog.strategy.label} readOnly />
        </div>
        <div>
          <label htmlFor="dataset">Dataset</label>
          <select
            id="dataset"
            ref={datasetSelect}
            value={datasetId}
            disabled={!datasets.length || busy}
            onChange={(event) => {
              const next = datasets.find((item) => item.id === event.target.value);
              setDatasetId(event.target.value);
              setWindowId(next?.windows[0]?.id ?? "");
              setCostId(next?.cost_profile_ids[0] ?? "");
              resetKey();
            }}
          >
            {datasets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="window">Window</label>
          <select
            id="window"
            ref={windowSelect}
            value={windowId}
            disabled={!dataset || busy}
            onChange={(event) => {
              setWindowId(event.target.value);
              resetKey();
            }}
          >
            {dataset?.windows.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id} · {item.start} to {item.end_exclusive}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="cost">Cost scenario</label>
          <select
            id="cost"
            ref={costSelect}
            value={costId}
            disabled={!dataset || busy}
            onChange={(event) => {
              setCostId(event.target.value);
              resetKey();
            }}
          >
            {catalog.cost_profiles
              .filter((item) => dataset?.cost_profile_ids.includes(item.id))
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
          </select>
        </div>
      </div>
      {dataset && (
        <p className="card-note">
          {dataset.synthetic ? "Synthetic correctness fixture" : "Retrospective market data"} ·{" "}
          {dataset.feed} · SHA-256 {dataset.content_sha256}
        </p>
      )}
      {!datasets.length && (
        <p className="unavailable-note">
          No approved dataset is available on this host. Check local dataset files and metadata.
        </p>
      )}
      {error && (
        <p role="alert" className={researchStyles["research-warning"]}>
          {error}
        </p>
      )}
      <Button type="submit" disabled={!dataset || busy}>
        {busy ? "Submitting…" : "Queue historical replay"}
      </Button>
    </form>
  );
}
