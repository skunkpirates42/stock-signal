import { describe, expect, it, vi } from "vitest";
import { Children, isValidElement, type ReactNode } from "react";

const RUN_ID = "123e4567-e89b-12d3-a456-426614174000";
vi.mock("@/lib/jobs/server", () => ({
  getJobs: vi.fn(async () => ({
    data: {
      runs: [
        {
          run_id: RUN_ID,
          state: "failed",
          attempt: { availability: "available", value: 2 },
          created_at: { availability: "available", value: "2026-09-24T12:00:00Z" },
        },
      ],
      next_cursor: RUN_ID,
    },
    warnings: [],
  })),
}));

import Page from "./page";
import { getJobs } from "@/lib/jobs/server";

function content(node: unknown): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (!isValidElement<{ children?: unknown; href?: string }>(node)) return "";
  return [node.props.href, ...Children.toArray(node.props.children as ReactNode)]
    .map(content)
    .join(" ");
}

describe("run history", () => {
  it("links job IDs and shows the persisted failed attempt", async () => {
    const page = await Page({ searchParams: Promise.resolve({}) });
    const text = content(page);
    expect(text).toMatch(/failed\s+· attempt\s+2/);
    expect(text).toContain(`/runs/${RUN_ID}`);
    expect(text).toContain(`/runs?cursor=${RUN_ID}`);
  });

  it("marks a running run whose worker stopped reporting", async () => {
    const running = (heartbeat: string) => ({
      run_id: RUN_ID,
      state: "running",
      attempt: { availability: "available", value: 1 },
      created_at: { availability: "available", value: "2026-09-24T12:00:00Z" },
      heartbeat_at: { availability: "available", value: heartbeat },
    });
    const show = async (heartbeat: string) => {
      vi.mocked(getJobs).mockResolvedValueOnce({
        data: { runs: [running(heartbeat)], next_cursor: null },
        warnings: [],
      } as never);
      return content(await Page({ searchParams: Promise.resolve({}) }));
    };
    expect(await show(new Date().toISOString())).not.toContain("no recent worker heartbeat");
    expect(await show("2026-09-24T12:00:05Z")).toContain("no recent worker heartbeat");
  });

  it("treats a cursor of a replaced job database as an unknown page, other failures as errors", async () => {
    const open = () => Page({ searchParams: Promise.resolve({ cursor: RUN_ID }) });
    vi.mocked(getJobs).mockRejectedValueOnce(
      Object.assign(new Error("gone"), { name: "DemoNotFound" }),
    );
    await expect(open()).rejects.toMatchObject({ digest: "NEXT_HTTP_ERROR_FALLBACK;404" });
    vi.mocked(getJobs).mockRejectedValueOnce(new Error("/runs responded 503"));
    await expect(open()).rejects.toThrow("responded 503");
  });
});
