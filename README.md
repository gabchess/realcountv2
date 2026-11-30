# RealCount

Find the follower rings that make up a bot network, then measure what removing them changes.

RealCount audits an account's followers by modelling them as a graph. Followers that share several
profile details at once form look-alike rings; the app draws those rings, shows the evidence behind
each one, and reports the follower count before and after the identified bots are removed.

The demo runs on a fictional 2,000-follower graph, so every number in it is safe to show and nothing
is ever removed for real.

## The story the app tells

| Step | Page | What it shows |
| --- | --- | --- |
| 1 | `/` Overview | 2,000 followers split into tiers, 80 of them inside look-alike rings |
| 2 | `/network` Network | The rings as a graph: every pair of followers linked by two or more shared details |
| 3 | `/groups` Groups | The evidence inside one ring, member by member |
| 4 | `/review` Review | Approve accounts individually, then run a practice removal |
| 5 | `/dashboard` Result | The removal summary: followers before and after, bots removed, rings collapsed |

The result page carries a copy button that puts the whole summary on the clipboard, ready for a demo
video or a write-up.

## Two halves, one repository

| Part | Where | What it is |
| --- | --- | --- |
| Browser demo | `src/` | TanStack Start + React, running a [Relate](https://relate.fyi) graph compiled to WASM inside a web worker over `public/graph-fixture.json` |
| Analysis toolkit | `realcount/` | Python CLI that builds, scores and reports on the same graph, with its Cypher in `queries/` |

`data/realcount-demo.rl` is the source of record for the fictional graph; the browser fixture is an
export of it. Both halves read the same ring definitions, so a ring drawn in the app matches the ring
the CLI reports.

## Run the browser demo

Use Node.js 24 or later.

```shell
npm ci
npm run dev      # http://localhost:5173
npm test         # graph reconstruction, review practice, network data, removal impact
npm run build
```

No credentials or environment file are needed: the graph and the practice flow live in browser
memory. The Base44 plugin warns that its backend is unconfigured locally, which is expected.

## Run the analysis toolkit

```shell
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,ui]"
realcount demo --database data/realcount-demo.rl     # build or reuse the synthetic graph
realcount report --database data/realcount-demo.rl   # follower tiers, rings, protection
pytest
```

The live commands (`realcount live`) talk to the X API and need your own credentials; the demo path
does not.

## Documentation

- `docs/judge-app.md`: how the browser app is built and tested
- `docs/video-script.md`: the 1 minute 55 second demo video script for the browser app
- `docs/demo-walkthrough.md`: one follower traced through the Python dashboard
- `docs/follower-review.md`, `docs/follower-evidence.md`: how a follower is scored and grouped
- `docs/live-mode.md`: running against a real account
- `DESIGN.md`: the graph model and the rules the app follows

## What RealCount does not claim

Shared profile details describe similarity, not intent. The app groups accounts and measures the
impact of a removal; it does not decide who runs an account or whether an account broke a rule. The
practice review records simulated decisions, so follow relationships never change.
