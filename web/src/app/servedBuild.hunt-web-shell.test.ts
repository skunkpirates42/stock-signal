import { spawn, type ChildProcess } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PHASE_PRODUCTION_BUILD } from "next/constants.js";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import nextConfig from "../../next.config";

const CONFIG = new URL("../../next.config.ts", import.meta.url).href;

let directory: string;
let server: ChildProcess | undefined;
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "served-build-"));
  mkdirSync(join(directory, ".next"));
  vi.spyOn(process, "cwd").mockReturnValue(directory);
});
afterEach(() => {
  vi.restoreAllMocks();
  server?.kill("SIGKILL");
  server = undefined;
  rmSync(directory, { recursive: true, force: true });
});

// Loads the configuration as `next build` does, or another command that Next runs in this phase.
function build(command = "next-build") {
  const title = process.title;
  process.title = `${command} (v0.0.0)`;
  try {
    nextConfig(PHASE_PRODUCTION_BUILD);
  } finally {
    process.title = title;
  }
}

// A process that loads the configuration as `next start` or `next dev` does, under the same name.
async function serve(phase: string) {
  const script = `
    process.title = "next-server (v0.0.0)";
    const { default: config } = await import(${JSON.stringify(CONFIG)});
    config(${JSON.stringify(phase)});
    console.log("ready");
    setInterval(() => {}, 1000);`;
  server = spawn(process.execPath, ["--input-type=module", "--eval", script], {
    cwd: directory,
    stdio: ["ignore", "pipe", "inherit"],
  });
  await once(server.stdout!, "data");
}

it("refuses a build that would replace the files of a running dashboard, until it stops", async () => {
  await serve("phase-production-server");
  expect(build).toThrow(`process ${server!.pid}`);
  expect(() => build("next-typegen")).not.toThrow();
  // Killed, so that it cannot tidy up after itself.
  server!.kill("SIGKILL");
  await once(server!, "exit");
  expect(build).not.toThrow();
});

it("builds next to `pnpm dev`, which has files of its own", async () => {
  await serve("phase-development-server");
  expect(build).not.toThrow();
});

it("builds when another program has the process number of a dashboard that was killed", async () => {
  await serve("phase-production-server");
  const records = join(directory, ".next", "serving");
  for (const name of readdirSync(records)) rmSync(join(records, name));
  writeFileSync(join(records, String(process.pid)), "");
  expect(build).not.toThrow();
});

it("starts the dashboard when the record cannot be written", () => {
  writeFileSync(join(directory, ".next", "serving"), "a file where the folder belongs");
  expect(() => nextConfig("phase-production-server")).not.toThrow();
});
