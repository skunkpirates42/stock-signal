import type { JobStatus } from "@/lib/jobs/contracts";

// The worker renews its lease every 5 seconds; after 30 the job store treats it as lost.
const WORKER_LEASE_MS = 30_000;

const ENDED_STATES: ReadonlySet<JobStatus["state"]> = new Set(["completed", "failed", "cancelled"]);

export function phaseLabel(state: JobStatus["state"]): string {
  return ENDED_STATES.has(state) ? "Last phase" : "Phase";
}

// Only a worker looking for work moves an abandoned run on, so it can stay "running" for long.
export function workerIsSilent(
  status: Pick<JobStatus, "state" | "heartbeat_at">,
  now = Date.now(),
): boolean {
  if (status.state !== "running" && status.state !== "cancel_requested") return false;
  if (status.heartbeat_at.availability !== "available") return false;
  return !(now - Date.parse(status.heartbeat_at.value) <= WORKER_LEASE_MS);
}
