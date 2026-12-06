# RealCount

RealCount helps you review your X followers. The signed-in browser app scores an uploaded list
using activity, whether accounts are in your network, and profile signals. The separate Python
toolkit uses a synthetic graph to explain look-alike groups and practice reviewing followers.

## Review followers in the browser

1. Sign in and upload a CSV or JSON list at `/`. Include a username or handle for each follower,
   and provide `in_network` as true or false if you know it. One upload accepts up to 2,000 rows.
   Uploading another file replaces your list.
2. Review the follower count, estimated bot count, and flagged accounts. **Bot clusters** are
   activity buckets for accounts marked outside your network: quiet for more than 90 days, or never
   posted. They are not graph rings.
3. **Unfollow** and **Unfollow selected** mark accounts removed from the app's list. They do not
   unfollow or block anyone on X.
4. **Send summary to Google Sheet** creates a spreadsheet with counts and flagged accounts if the
   app's Google Sheets connector is configured.

## Two halves, one repository

| Part | Where | What it is |
| --- | --- | --- |
| Browser app | `src/`, `base44/` | TanStack Start + React. Scores uploads in the browser and stores scored records in Base44. |
| Analysis toolkit | `realcount/`, `queries/` | Python CLI and local Streamlit dashboard for a fictional 2,000-follower [Relate](https://relate.fyi) graph. |

## Run the browser app

Use Node.js 24 or later.

```shell
npm ci
npm test
npm run lint
npm run build
```

These checks do not need a backend. To sign in and use the follower tools, install the Base44 CLI
and link the clone to a development app you can access:

```shell
npm install -g base44@latest
base44 login
base44 link
base44 dev
```

`npm run dev` starts Vite alone, not a Base44 backend. For the linked app setup and publishing
after syncing, see [Local development with Git sync](https://docs.base44.com/developers/app-code/local-development/git-sync).

## Run the analysis toolkit

Use Python 3.11 or later.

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

- [Judge app graph](docs/judge-app.md): the retained synthetic fixture, export and WASM tests.
- [Demo video script](docs/video-script.md): the archived script for the hackathon browser demo.
- [Demo walkthrough](docs/demo-walkthrough.md): trace a follower through the Python dashboard.
- [Follower evidence](docs/follower-evidence.md) and [follower review](docs/follower-review.md):
  synthetic graph scoring, groups and simulation.
- [Live mode](docs/live-mode.md): the separate Python CLI workflow for your own X account.
- [Design](DESIGN.md): the browser app's layout and controls.

## What RealCount does not claim

Scores are heuristics, not verdicts. Shared profile details describe similarity, not intent.
Neither the browser app's removal controls nor the synthetic toolkit's practice review change
follow relationships on X.
