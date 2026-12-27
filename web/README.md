# web

The stock-signal dashboard: Next.js 16, React 19 and TypeScript. It reads from the Flask
API in `../dashboard` (`FLASK_API_URL`, default `http://127.0.0.1:8000`).

Use the Node version in the root [`.nvmrc`](../.nvmrc), which CI also reads.
Run `nvm install` and `nvm use` from the repository root before working here.
The package requires Node 26 or newer; `.npmrc` enables `engine-strict`, so pnpm
fails installation on an incompatible Node version. Use the pnpm version declared
in `package.json`.

```bash
pnpm install
pnpm dev     # http://localhost:3000
pnpm test    # pure/static tests and mounted React lifecycle tests
pnpm lint
pnpm build
```

`pnpm build` stops with a message while a dashboard runs from the same folder, because a build
replaces the files that the dashboard serves. Stop it first, or build in another checkout.

Logic lives in `src/lib/` with tests alongside, components in `src/components/`, and
design tokens in `src/styles/tokens.css`. `/system` shows every shared component in each
of its states. See the [main README](../README.md) for the pages, the design-system checks
and how to run the API with sample data.

Demo results and replay jobs live in `src/lib/demo/` and `src/lib/jobs/`. Each feature's
`contracts.ts` contains browser-safe types and response readers, `presentation.ts` contains
browser-safe display helpers, and `server.ts` fetches from Flask. `src/lib/backend.ts`
owns the backend URL and read timeout. Backend access modules import `server-only`, so
Next rejects accidental Client Component imports during compilation. Client Components
use shared contracts/helpers, local API routes, or the explicit Server Actions in
`src/lib/actions.ts`. Vitest aliases the marker only for server unit tests; Next builds
enforce the real boundary.

Flask responses are consumed through explicit `Read<T>` readers at each JSON boundary.
Lint requires `read…(await response.json(), path)` (including composed readers); server
proxies may forward JSON through `Response.json` without consuming it. Demo readers
retain the backend schema-validation contract for nested saved records. Browser replay
mutations validate the run ID or error code they consume without deepening that contract.

Submission and cancellation have a 35-second browser deadline, including reading the
response body, allowing the local proxy's 30-second upstream budget to finish first.
Timeout and unreadable/network outcomes do not prove that a submission failed: retrying
unchanged choices reuses the same idempotency key to look up the accepted run. Changing
choices or receiving a validated idempotency conflict starts a new key. Cancellation
failures restore the control and ask the user to check the run's refreshed status.

## Interaction tests and production smoke

`pnpm test` keeps pure logic and static rendering tests in Node. Tests marked
`@vitest-environment jsdom` mount real React components with Testing Library for
replay submission, cancellation, terminal job states, account changes, stale data,
API failure recovery, visibility scheduling and unmount cleanup. They stub only
network responses and Next navigation; React hooks and polling effects run normally.

With the root `.venv` dependencies installed as described in the main README:

```bash
pnpm exec playwright install chromium
pnpm build
pnpm test:smoke
pnpm test:interactions
```

Playwright starts the production app on port 13000 and a Flask API on port 18000.
Both ports must be free. The API replays the bundled synthetic fixture into temporary
storage; it does not use your dashboard database or start a trading engine.
The smoke gate checks that six top-level pages return 200, display their page title,
and produce no browser errors or error boundary. Interaction flows exercise signal
filters, shared URLs and browser history, keyboard expansion and definitions, native
disclosures, stale prices and a real local replay queue/retry/cancel round trip.
The replay test loses an already accepted response and verifies that retry returns
the same run. No worker or broker starts and no paid explanation is requested.
Browser fixtures reject requests outside the local servers. Run all browser tests
with `pnpm exec playwright test`; CI runs both gates after the production build.
Failed tests retain traces in `test-results/`; CI uploads them as `playwright-traces`.

After `pnpm build`, run `pnpm test:performance` separately with the fixture server
ports free. It checks five routes against small and large datasets in about six
minutes. The default Playwright run and CI skip these timing checks. See the
[performance measurements](../docs/frontend/performance-evidence.md) for the
request limits, timing budgets and recorded results.
