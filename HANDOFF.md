# Handoff: RealCount (Neo4j Hackathon)

## State of this app
This Base44 app is the interactive browser demo. It runs a Relate (WASM) graph in a web worker over a
fictional exported graph (`public/graph-fixture.json`). No entities, no server routes, no agents.

Working pages: `/` overview, `/followers/:id`, `/groups`, `/groups/:id`, `/network`, `/dashboard`, `/review`.

## One repository
`gabchess/realcountv2` holds both halves at the repository root: the browser demo in `src/` and the
Python analysis toolkit in `realcount/`, `queries/`, `prompts/`, `docs/` and `data/`. The older
`gabchess/realcount` repository still carries the retired `judge-app/` copy of the app and is kept
only for history; nothing here depends on it.

The app and the repo are the same tree, so a change lands in one place. `.github/workflows/` is the
one gap: writing workflow files needs the GitHub `workflow` scope, which the connection does not
have, so `synthetic-audit.yml` still has to be added by hand or with that scope granted.

## MCP
`base44/mcp/config.json` is `{"auth": "oauth"}`. OAuth mode, opt-out exposure. Because the app has no
entities beyond the built-in User, no agents and no server routes, the published server exposes only
the User entity tools. Adding a server route plus a `tools.functions[]` entry is how you expose graph
data. Auth routes exist: `/login`, `/register`, `/forgot-password`, `/reset-password`, `/mfa`,
`/oauth/consent`. The app must be republished for config changes to go live.

## Git sync
Bound to `gabchess/realcountv2`, main branch. Commits land on main directly; the app follows main.
Because sync reconciles the whole tree, check after an app-side change that `realcount/`, `queries/`
and `docs/` are still present before recording the demo.

## Verification
`npx vite build` passes. `tests/graph-practice.test.js` covers graph reconstruction, review practice,
network view data and removal impact.
