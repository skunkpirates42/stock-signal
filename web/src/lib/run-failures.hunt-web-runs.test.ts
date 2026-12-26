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
// SQLite waits 30 seconds for a lock, after the seconds that checking a large dataset takes.
const LOCKED_STORE_ANSWER_MS = 39_000;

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

async function stalledBody(init: RequestInit) {
  const body = new ReadableStream({
    start(stream) {
      init.signal!.addEventListener("abort", () => stream.error(init.signal!.reason));
    },
  });
  return new Response(body, { headers: { "Content-Type": "application/json" } });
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

it.each([
  ["headers", answerAfter(10 * 60_000, () => new Response())],
  ["body", stalledBody],
])("says that a service with stalled %s timed out, since it may have acted", async (_, answer) => {
  flask.mockImplementation(answer);
  const [queued, cancelled] = await bothOutcomes();
  expect(queued).toMatchObject({
    ok: false,
    keyRejected: false,
    message: expect.stringContaining("timed out"),
  });
  expect(cancelled).toMatchObject({
    ok: false,
    message: expect.stringContaining("timed out"),
  });
});

it.each([
  ["an error page, as on a full disk", 500, "text/html"],
  ["an unreadable reply", 202, "application/json"],
])("tells a dashboard that answers with %s from one that is gone", async (_, status, type) => {
  flask.mockImplementation(
    async () => new Response("<h1>Error</h1>", { status, headers: { "Content-Type": type } }),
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
