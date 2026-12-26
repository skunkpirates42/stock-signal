import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cancelJob, submitJob } from "@/lib/job-proxy";
import { queueReplayRun, requestRunCancel } from "@/lib/runRequests";

const RUN_ID = "123e4567-e89b-12d3-a456-426614174000";
const choices = {
  strategy_id: "stock-signal",
  dataset_id: "dataset",
  window_id: "window",
  cost_profile_id: "base-v2",
  idempotency_key: "click-0001",
};
// SQLite waits 30 seconds for a lock, after the up to 4 that checking a large dataset takes.
const LOCKED_STORE_ANSWER_MS = 34_000;

const flask = vi.fn<(init: RequestInit) => Promise<Response>>();

/** The browser code, the proxy and a stand-in for Flask, connected as in the dashboard. */
function connect() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      if (url.startsWith("http")) return flask(init);
      const request = new Request(`http://localhost:3000${url}`, {
        method: init.method,
        body: init.body,
        headers: { Host: "localhost:3000", Origin: "http://localhost:3000", ...init.headers },
      });
      return url.endsWith("/cancel") ? cancelJob(request, RUN_ID) : submitJob(request);
    }),
  );
}

function answerAfter(milliseconds: number, answer: () => Response) {
  return (init: RequestInit) =>
    new Promise<Response>((resolve, reject) => {
      init.signal!.addEventListener("abort", () => reject(init.signal!.reason));
      setTimeout(() => resolve(answer()), milliseconds);
    });
}

async function bothOutcomes() {
  const pending = Promise.all([queueReplayRun(choices), requestRunCancel(RUN_ID)]);
  await vi.advanceTimersByTimeAsync(120_000);
  return pending;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "error").mockImplementation(() => {});
  // The built-in one runs on a clock that fake timers do not move.
  vi.spyOn(AbortSignal, "timeout").mockImplementation((milliseconds) => {
    const controller = new AbortController();
    setTimeout(() => controller.abort(new DOMException("Timed out", "TimeoutError")), milliseconds);
    return controller.signal;
  });
  connect();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("waits long enough to hear that the job store is locked", async () => {
  flask.mockImplementation(
    answerAfter(LOCKED_STORE_ANSWER_MS, () =>
      Response.json({ error: { code: "job_store_busy" } }, { status: 503 }),
    ),
  );
  const [queued, cancelled] = await bothOutcomes();
  expect(queued).toMatchObject({ ok: false, message: expect.stringContaining("busy") });
  expect(cancelled).toMatchObject({ ok: false, message: expect.stringContaining("busy") });
});

it("does not call a service that never answers unavailable, since it may have acted", async () => {
  flask.mockImplementation(answerAfter(10 * 60_000, () => new Response()));
  const [queued, cancelled] = await bothOutcomes();
  expect(queued).toMatchObject({
    ok: false,
    keyRejected: false,
    message: expect.stringContaining("may still have been queued"),
  });
  expect(cancelled).toMatchObject({
    ok: false,
    message: expect.stringContaining("Check the run status"),
  });
});

it("tells a dashboard that answers with a fault, as on a full disk, from one that is gone", async () => {
  flask.mockImplementation(
    async () =>
      new Response("<h1>Internal Server Error</h1>", {
        status: 500,
        headers: { "Content-Type": "text/html" },
      }),
  );
  const faults = await bothOutcomes();
  flask.mockRejectedValue(new TypeError("fetch failed"));
  const gone = await bothOutcomes();
  for (const [index, fault] of faults.entries()) {
    expect(fault).toMatchObject({ ok: false, message: expect.stringContaining("log") });
    expect(fault).not.toEqual(gone[index]);
  }
  expect(gone[0]).toMatchObject({ message: expect.stringContaining("unavailable") });
});
