# Handoff: RealCount

## State of this app
The signed-in Base44 app has one follower overview at `/`. It parses and scores CSV or JSON
uploads in the browser and saves records through the signed-in functions in
[`src/lib/server-fns.js`](src/lib/server-fns.js) to the
[`Follower` entity](base44/entities/Follower.jsonc). Removal controls update the stored
`removed` flag without calling X. The Google Sheets export uses the app's connector.
There are no custom HTTP API routes or Base44 agents.

## One repository
`gabchess/realcountv2` holds both halves at the repository root: the browser app in `src/` and the
Python analysis toolkit in `realcount/`, `queries/`, `prompts/`, `scripts/`, `tests/`, `docs/` and
`data/`. `gabchess/realcount` is retired and kept only for history; nothing here depends on it.

The app and the repo are the same tree, so a change lands in one place. CI lives in
`.github/workflows/`: `app.yml` runs the browser tests, lint and build; `synthetic-audit.yml` runs the
Python report and `pytest`. `.githooks/pre-commit` runs gitleaks; enable it with
`git config core.hooksPath .githooks`.

## MCP
[`base44/mcp/config.json`](base44/mcp/config.json) sets OAuth authentication. The repo has a
`Follower` entity in addition to `User`, and no explicit MCP tool list. Check tool access in
[Base44's MCP settings](https://docs.base44.com/Integrations/app-mcp) for the published app.
Auth routes exist: `/login`, `/register`, `/forgot-password`, `/reset-password`, `/mfa`,
`/oauth/consent`. [Relate MCP](docs/agent-access.md) is separate and reads the local synthetic graph.

## Git sync
The Base44 app follows the `main` branch of `gabchess/realcountv2`. After an app-side sync, check
that `realcount/`, `queries/` and `docs/` are still present. See the
[README](README.md#run-the-browser-app) for verification and publishing.

## Verification
Run `npm test`, `npm run lint` and `npm run build`. `tests/graph-practice.test.js` covers the
retained synthetic graph code: reconstruction, review practice, network view data and removal
impact. It does not exercise the signed-in overview or its Base44 backend.
