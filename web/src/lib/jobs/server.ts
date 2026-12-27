import "server-only";

import { demoGet, DemoNotFound, DemoRequestRefused } from "@/lib/demo/server";
import { isOpaqueDemoId } from "@/lib/demo/contracts";
import { readReplayCatalog, readJobsPage, readJobDetail } from "@/lib/jobs/contracts";

export function getReplayCatalog() {
  return demoGet("/replay-catalog", readReplayCatalog);
}

export function getJobs(cursor?: string) {
  if (cursor !== undefined && !isOpaqueDemoId(cursor))
    throw new DemoNotFound("Demo cursor was not found");
  const query = new URLSearchParams({ limit: "25" });
  if (cursor) query.set("cursor", cursor);
  return demoGet(`/runs?${query}`, readJobsPage).catch((error: unknown) => {
    // The API answers 400, not 404, for a cursor it does not know; the page size is fixed.
    if (cursor && error instanceof DemoRequestRefused)
      throw new DemoNotFound("Demo cursor was not found");
    throw error;
  });
}

export function getJob(runId: string) {
  if (!isOpaqueDemoId(runId)) throw new DemoNotFound("Demo job was not found");
  return demoGet(`/runs/${encodeURIComponent(runId)}`, readJobDetail);
}
