import { spawnSync } from "node:child_process";
import {
  chmodSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, expect, it } from "vitest";

const HOOK = fileURLToPath(new URL("../../../scripts/lint-edited-web-files.sh", import.meta.url));

// Git sets GIT_DIR for its own hooks; `git init` below would then change the real repository.
const cleanEnv = {
  ...process.env,
  ...Object.fromEntries(
    Object.keys(process.env)
      .filter((name) => name.startsWith("GIT_"))
      .map((name) => [name, undefined]),
  ),
};

let directory: string;
beforeEach(() => {
  directory = realpathSync(mkdtempSync(join(tmpdir(), "lint-hook-")));
});
afterEach(() => rmSync(directory, { recursive: true, force: true }));

// A checkout with this name, one edited file, and a pnpm that notes its arguments and finds an error.
function editIn(checkout: string, file: string) {
  const repo = join(directory, checkout);
  const path = join(repo, "web", file);
  mkdirSync(join(path, ".."), { recursive: true });
  writeFileSync(path, "");
  spawnSync("git", ["init", "-q", repo], { env: cleanEnv });
  const calls = join(directory, "calls");
  const pnpm = join(directory, "pnpm");
  writeFileSync(
    pnpm,
    `#!/bin/sh\nprintf '%s\\n' "$@" >> '${calls}'\n[ "$2" != eslint ] || { echo "a lint error"; exit 1; }\n`,
  );
  chmodSync(pnpm, 0o755);
  const run = spawnSync("sh", [HOOK], {
    input: JSON.stringify({ cwd: repo, tool_input: { file_path: path } }),
    env: { ...cleanEnv, PATH: `${directory}:${process.env.PATH}` },
    encoding: "utf8",
  });
  return { path, status: run.status, stderr: run.stderr, calls };
}

it.each([
  ["stock-signal", "src/app/research/[resultId]/page.tsx"],
  ["My Projects/stock-signal", "src/app/page.tsx"],
  ["Sam's Mac/stock-signal", "src/app/page.tsx"],
])("formats and lints the edited file in the checkout %s", (checkout, file) => {
  const { path, status, stderr, calls } = editIn(checkout, file);
  expect({ status, stderr }).toEqual({ status: 2, stderr: "a lint error\n" });
  expect(readFileSync(calls, "utf8").split("\n")).toEqual([
    ...["exec", "prettier", "--write", "--ignore-unknown", path],
    ...["exec", "eslint", path, ""],
  ]);
});
