import { spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { NextConfig } from "next";
import { PHASE_PRODUCTION_BUILD, PHASE_PRODUCTION_SERVER } from "next/constants.js";

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "same-origin" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // `next dev` refuses its own scripts to a page opened at another name than localhost, which
  // leaves that page without refreshes and buttons.
  allowedDevOrigins: ["127.0.0.1", "[::1]"],
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

// `next build` replaces the files that a running `next start` serves. Pages opened after that get
// no scripts: old figures stay, nothing refreshes and no button works. So each server leaves its
// process number here, and a build stops while one of them runs.
const servingRecords = () => join(process.cwd(), ".next", "serving");

function recordServer() {
  try {
    mkdirSync(servingRecords(), { recursive: true });
    writeFileSync(join(servingRecords(), String(process.pid)), "");
  } catch {
    // A full disk must not keep the dashboard from starting.
  }
}

function runningServer(): string | undefined {
  let pids: string[];
  try {
    pids = readdirSync(servingRecords());
  } catch {
    return undefined;
  }
  // A killed server leaves its record, and another program may have its number by now.
  return pids.find((pid) => {
    const { stdout } = spawnSync("ps", ["-p", pid, "-o", "command="], { encoding: "utf8" });
    return stdout?.trimStart().startsWith("next-server");
  });
}

export default function config(phase: string): NextConfig {
  if (phase === PHASE_PRODUCTION_SERVER) recordServer();
  // `next typegen` loads the configuration in the build phase too, but replaces nothing.
  if (phase === PHASE_PRODUCTION_BUILD && process.title.startsWith("next-build")) {
    const pid = runningServer();
    if (pid) {
      throw new Error(
        `A dashboard is running from this folder (process ${pid}), and a build would break it. Stop it first, or build in another checkout.`,
      );
    }
  }
  return nextConfig;
}
