import { displayedMetricBasis } from "@/lib/savedResult";
import researchStyles from "@/styles/research.module.css";
import AvailableValue from "@/components/AvailableValue";
import Card from "@/components/Card";
import JobActions from "@/components/JobActions";
import ArtifactEntry from "@/lib/demo/ArtifactEntry";
import type { Availability } from "@/lib/demo/contracts";
import { availabilityText } from "@/lib/demo/presentation";
import type { JobDetail as JobDetailRecord } from "@/lib/jobs/contracts";
import { phaseLabel, workerIsSilent } from "@/lib/jobs/presentation";
import { formatTimestamp, labelFromKey } from "@/lib/format";
import { describeObservation } from "@/lib/observation";
import PageHeader from "@/components/PageHeader";
import ScopeNote from "@/components/ScopeNote";
import Page from "@/components/Page";

function formatRecordedValue<T>(
  observation: Availability<T>,
  formatValue: (value: T) => string,
): string {
  return observation.availability === "available"
    ? formatValue(observation.value)
    : `Unavailable: ${observation.detail}`;
}

export default function JobDetail({
  detail,
  warnings,
}: {
  detail: JobDetailRecord;
  warnings: string[];
}) {
  const { run, status, result, artifacts } = detail;
  const provenanceLabel = run.provenance.synthetic
    ? "Synthetic correctness"
    : run.provenance.retrospective
      ? "Retrospective market data"
      : "Historical simulation";
  return (
    <Page>
      <PageHeader
        back={{ href: "/runs", label: "Run history" }}
        eyebrow={provenanceLabel}
        title="Historical run"
        aside={<span className="micro">{labelFromKey(status.state)}</span>}
      />
      <ScopeNote>
        Paper-only replay. Its result can’t start data collection, place an order, or promote a
        strategy.
      </ScopeNote>
      {warnings.map((warning) => (
        <p className={researchStyles["research-warning"]} key={warning}>
          {warning}
        </p>
      ))}
      <JobProgress status={status} />
      <QueuedConfiguration run={run} />
      <JobResult status={status} result={result} artifacts={artifacts} />
    </Page>
  );
}

function JobProgress({ status }: Pick<JobDetailRecord, "status">) {
  const silent = workerIsSilent(status);
  return (
    <Card title="Progress">
      <dl className={researchStyles["config-grid"]}>
        <div>
          <dt>State</dt>
          <dd>{labelFromKey(status.state)}</dd>
        </div>
        <div>
          <dt>{phaseLabel(status.state)}</dt>
          <dd>{formatRecordedValue(status.phase, String)}</dd>
        </div>
        <div>
          <dt>Attempt</dt>
          <dd>{formatRecordedValue(status.attempt, String)}</dd>
        </div>
        <div>
          <dt>Created</dt>
          <dd>{formatRecordedValue(status.created_at, formatTimestamp)}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>{formatRecordedValue(status.started_at, formatTimestamp)}</dd>
        </div>
        <div>
          <dt>Last heartbeat</dt>
          <dd>{formatRecordedValue(status.heartbeat_at, formatTimestamp)}</dd>
        </div>
        <div>
          <dt>Ended</dt>
          <dd>{formatRecordedValue(status.ended_at, formatTimestamp)}</dd>
        </div>
        <div>
          <dt>Run ID</dt>
          <dd className="num">{status.run_id}</dd>
        </div>
      </dl>
      {status.state === "queued" && (
        <p className="card-note">
          Waiting for the separate local worker to claim this run. If one is running and nothing
          happens, compare the job database that it and the dashboard print when they start.
        </p>
      )}
      {silent && (
        <p className={researchStyles["research-warning"]}>
          No worker heartbeat for more than 30 seconds, so the worker on this run may have stopped.
          The next time a worker looks for work, which can be after another run, it{" "}
          {status.state === "cancel_requested"
            ? "marks this run cancelled. To settle it now, cancel it again."
            : "starts this run again or marks it failed."}
        </p>
      )}
      {status.state === "cancel_requested" && !silent && (
        <p className="card-note">
          Cancellation requested. The worker is stopping the current attempt.
        </p>
      )}
      {status.state === "cancelled" && (
        <p className="card-note">This run was cancelled before a result was published.</p>
      )}
      {status.state === "failed" && (
        <p role="alert" className={researchStyles["research-warning"]}>
          {"code" in status.failure
            ? `${status.failure.code}: ${status.failure.summary}`
            : "The run failed without a recorded summary."}
        </p>
      )}
      <JobActions status={status} workerSilent={silent} />
    </Card>
  );
}

function QueuedConfiguration({ run }: Pick<JobDetailRecord, "run">) {
  return (
    <Card title="Exact queued configuration">
      <dl className={researchStyles["config-grid"]}>
        <div>
          <dt>Strategy</dt>
          <dd>
            {run.strategy_id} · {availabilityText(run.strategy_version)}
          </dd>
        </div>
        <div>
          <dt>Variant</dt>
          <dd>{run.variant}</dd>
        </div>
        <div>
          <dt>Dataset ID</dt>
          <dd className="num">{run.dataset_id}</dd>
        </div>
        <div>
          <dt>Dataset digest</dt>
          <dd className="num">{availabilityText(run.dataset_sha256)}</dd>
        </div>
        <div>
          <dt>Selected data digest</dt>
          <dd className="num">{availabilityText(run.selected_data_sha256)}</dd>
        </div>
        <div>
          <dt>Window</dt>
          <dd>
            {run.window.name} ({run.window.role}): {formatTimestamp(run.window.start)} inclusive to{" "}
            {formatTimestamp(run.window.end_exclusive)} exclusive
          </dd>
        </div>
        <div>
          <dt>Symbols</dt>
          <dd>{run.symbols.join(", ") || "Unavailable: no symbols were recorded."}</dd>
        </div>
        {Object.entries(run.observed_bounds).map(([boundName, observation]) => (
          <div key={boundName}>
            <dt>Observed {labelFromKey(boundName)}</dt>
            <dd>{availabilityText(observation)}</dd>
          </div>
        ))}
        <div>
          <dt>Feed</dt>
          <dd>{availabilityText(run.feed)}</dd>
        </div>
        <div>
          <dt>Fill policy</dt>
          <dd>{availabilityText(run.fill_policy)}</dd>
        </div>
        <div>
          <dt>Session policy</dt>
          <dd>{availabilityText(run.session_policy)}</dd>
        </div>
        <div>
          <dt>Cost scenario</dt>
          <dd>
            {run.cost_policy.id}: {run.cost_policy.spread_bps} spread bps,{" "}
            {run.cost_policy.slippage_bps_per_fill} slippage bps per fill,{" "}
            {run.cost_policy.fee_per_share_per_fill} fee per share
          </dd>
        </div>
        <div>
          <dt>Cost evidence</dt>
          <dd>{run.cost_policy.evidence}</dd>
        </div>
        <div>
          <dt>Accounting</dt>
          <dd>
            {run.accounting.mode}; {run.accounting.coverage}; version:{" "}
            {availabilityText(run.accounting.version)}; unresolved:{" "}
            {run.accounting.unresolved.join(", ") || "none declared"}
          </dd>
        </div>
        <div>
          <dt>Evaluation</dt>
          <dd>{run.provenance.evaluation}</dd>
        </div>
        <div>
          <dt>Code revision</dt>
          <dd>{availabilityText(run.code.revision)}</dd>
        </div>
        <div>
          <dt>Source digest</dt>
          <dd className="num">{availabilityText(run.code.source_sha256)}</dd>
        </div>
        <div>
          <dt>Working diff digest</dt>
          <dd className="num">{availabilityText(run.code.working_diff_sha256)}</dd>
        </div>
      </dl>
    </Card>
  );
}

function JobResult({
  status,
  result,
  artifacts,
}: Pick<JobDetailRecord, "status" | "result" | "artifacts">) {
  return (
    <Card title="Result">
      {result ? (
        <>
          <p className="card-note">
            Python saved these metrics under its declared basis. Missing amounts remain unavailable.
          </p>
          <dl className={researchStyles["metric-grid"]}>
            {Object.entries(result.metrics).map(([metricName, metric]) => (
              <div key={metricName}>
                <dt>{labelFromKey(metricName)}</dt>
                <dd className="num">
                  <AvailableValue {...describeObservation(metricName, metric)} />
                </dd>
                <small>
                  {metric.unit} · {displayedMetricBasis(metricName, metric.basis)}
                </small>
              </div>
            ))}
          </dl>
          <p className="card-note">
            Accounting coverage: {result.accounting.coverage}. Result ID:{" "}
            <span className="num">{result.id}</span>.
          </p>
          {result.limitations.length > 0 && (
            <ul className={researchStyles["research-listing"]}>
              {result.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          )}
          <h3>Published artifacts</h3>
          <ul className={researchStyles["artifact-list"]}>
            {artifacts.map((artifact) => (
              <li key={artifact.id}>
                <ArtifactEntry
                  artifact={artifact}
                  href={`/api/demo/v1/runs/${status.run_id}/artifacts/${artifact.id}`}
                />
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="unavailable-note">
          {status.state === "completed"
            ? "Unavailable: this completed legacy job has no published result record."
            : "No result is published for this job."}
        </p>
      )}
    </Card>
  );
}
