# Handoff: RealCount (Neo4j Hackathon)

## State of this app
This Base44 app is the interactive browser demo. It runs a Relate (WASM) graph in a web worker over a
fictional exported graph (`public/graph-fixture.json`). No entities, no server routes, no agents.

Working pages: `/` overview, `/followers/:id`, `/groups`, `/groups/:id`, `/network`, `/dashboard`, `/review`.

## What is newer here than in the GitHub repo
Repo: `gabchess/realcount`, subdirectory `judge-app/`. Last commit touching it: `7e4f03e`
(2026-11-29 10:58 UTC, "feat: add an interactive Relate browser demo").

Built after that commit, and present ONLY in this app:

- `src/network/` (`NetworkPage.jsx`, `NetworkFigure.jsx`, `RingTraits.jsx`)
- `src/summary/` (`Summary.jsx`, `SummaryStats.jsx`, `SummaryRings.jsx`, `ImpactPanel.jsx`, `impact.js`)
- `src/graph/network.js` (ring/connection extraction)
- `src/routes/network.jsx`, `src/routes/dashboard.jsx`
- ring + summary styles appended to `src/index.css`
- `src/components/AppHeader.jsx` gained the Network and Dashboard entries

Every one of the repo's 64 source paths already exists in this app, so a repo-to-app sync would
roll the app backwards. The useful direction is app-to-repo, through a branch and a merge to `main`.

## MCP
`base44/mcp/config.json` is `{"auth": "oauth"}`. OAuth mode, opt-out exposure. Because the app has no
entities beyond the built-in User, no agents and no server routes, the published server exposes only
the User entity tools. Adding a server route plus a `tools.functions[]` entry is how you expose graph
data. Auth routes exist: `/login`, `/register`, `/forgot-password`, `/reset-password`, `/mfa`,
`/oauth/consent`. The app must be republished for config changes to go live.

## Git sync
Not bound to a repository. Workspace settings > Git is where a repo is connected. A private scratch
repo exists for testing sync output before touching the real one: `gabchess/realcount-sync-probe`
(contains only a README, so anything appearing after connecting is sync's own output).

## Verification
`npx vite build` passes. `tests/graph-practice.test.js` covers graph reconstruction, review practice,
network view data and removal impact.
