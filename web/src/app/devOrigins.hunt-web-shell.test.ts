import type { IncomingMessage, ServerResponse } from "node:http";
import { blockCrossSiteDEV } from "next/dist/server/lib/router-utils/block-cross-site-dev";
import { afterEach, expect, it, vi } from "vitest";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants.js";
import nextConfig from "../../next.config";

afterEach(() => vi.restoreAllMocks());

// Runs the check of `next dev` itself on a script that the page at this address asks for.
function devServerRefuses(origin: string) {
  const request = { url: "/_next/static/chunks/app.js", headers: { origin } };
  const response = { statusCode: 200, end: () => undefined };
  return blockCrossSiteDEV(
    request as unknown as IncomingMessage,
    response as unknown as ServerResponse,
    nextConfig(PHASE_DEVELOPMENT_SERVER).allowedDevOrigins,
    undefined,
  );
}

it("lets every loopback address run the scripts of `pnpm dev`, and no other site", () => {
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  expect(devServerRefuses("http://localhost:3000")).toBe(false);
  expect(devServerRefuses("http://127.0.0.1:3000")).toBe(false);
  expect(devServerRefuses("http://[::1]:3000")).toBe(false);
  expect(devServerRefuses("http://example.com")).toBe(true);
});
