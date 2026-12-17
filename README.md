# RealCount

Open-source follower audit for X. It scores every follower with Python heuristics, and removes only the accounts the owner approves, by block then unblock, paced and journaled.

On my own account (@gabe_onchain, 17 Dec 2026) it read 5,235 followers:

| Count | What it is |
| --- | --- |
| 3,011 | Last post 60 or more days ago, or never posted. |
| 593 | Likely bots (two or more signal types at once). |
| 585 | Match both rules and count once. |
| 3,019 | Flagged: 3,011 + 593 - 585. |
| 2,216 | Not flagged: 5,235 - 3,019. |
| 2,565 | Approved removal: the list I froze by hand. |
| 454 | Flagged, kept: 3,019 - 2,565. Of these, 453 are mutual, verified or protected, and 1 was removed in the pre-run test. |

Interactive demo: [web/demo](web/demo), built to be served at gabeonchain.com/realcount. It uses aggregate and synthetic data and needs no login.

## How it works

1. **Read.** X API v2, read-only: followers with profile fields, public counts and the most recent post id.
2. **Score.** [realcount/signals.py](realcount/signals.py) flags activity, avatar, bio, handle, follow counts and account age. Scores are heuristics.
3. **Approval gate.** The owner reviews the candidates and freezes the list with a typed count. Mutual, verified and protected accounts are refused.
4. **Approved removal.** Block, then unblock 5 to 20 s later, with 30 to 40 s between accounts. Any 429, 403 or 401, a lock or a challenge stops the run. A failed unblock is retried up to 3 times, then the run stops with the account flagged.
5. **Journal.** One JSONL line per write. A STOP file halts the run. Run files are 0600 and can be purged after 30 days.
6. **Clean census.** What is left is the followers not flagged, plus the ones you kept.

The removal step was proven through an X connector inside an agent session (X's hosted MCP, signed in as the owner). Self-serve X API v2 apps get a 403 on POST and DELETE /2/users/:id/blocking: those endpoints are Enterprise-only. The runner does not call X itself. It tells the caller the next write and journals the response, so the same gate works with any transport that can block and unblock.

## Quick start: synthetic demo, no credentials

Python 3.11 or later.

    python -m venv .venv && . .venv/bin/activate
    pip install -e ".[dev,ui]"
    realcount demo --database data/realcount-demo.rl     # 2,000 synthetic followers in a local graph
    realcount report --database data/realcount-demo.rl
    pytest

## Audit a real snapshot

A snapshot is X API v2 user rows: {"fetched_at", "users", "posts"}. Get it from your own app with realcount live ingest, or from any client that returns the same fields.

    realcount live estimate --followers 5000            # cost before any read
    realcount live ingest --owner-id 101 --cap-usd 10 --page-size 100 --max-pages 50
    realcount live audit --owner-id 101                 # aggregate counts only

    realcount pipeline audit score snapshot.json --out-dir runs/2026-12-17
    # writes scored.json, candidates.csv and summary.json, all 0600

Reading 5,000 of your own followers with your own app is about $5 at the Owned Read rate ($0.001 per user) or $50 at the standard rate. Check your X console.

## Run an approved list

    realcount pipeline run freeze runs/r1 approved.csv --approve 2565
    realcount pipeline run next runs/r1                          # {"action": "block", "seq": "1", ...}
    realcount pipeline run record runs/r1 1 block OK '{"data":{"blocking":true}}' --wait
    realcount pipeline run stats runs/r1
    realcount pipeline run stop runs/r1 "by hand"
    realcount pipeline run purge runs/r1 --days 30

next exits 3 when the run is stopped and 4 when it is done. See [docs/soft-block-runner.md](docs/soft-block-runner.md).

## Web demo

[web/demo](web/demo) is a static page served at /realcount/: plain HTML, CSS and ES modules, no build and no login. It shows the aggregate counts above, a synthetic run with masked handles, and scores an uploaded CSV or JSON file in the browser with a port of the Python scorer. A parity test holds the port to the Python results.

    python scripts/make_web_demo.py            # regenerate synthetic data and the parity fixture
    realcount pipeline export web web/demo/realcount/data --owner gabe_onchain --summary runs/r1/summary.json --approved 2565
    cd web/demo && npm test && python3 -m http.server 4173

## Repository layout

| Path | What it holds |
| --- | --- |
| realcount/signals.py | The scorer. |
| realcount/audit.py | Snapshot rows to scored rows and aggregate counts. |
| realcount/runner.py | Approval gate, journal, pace and kill switch. |
| realcount/export.py | Masked, id-free JSON for the web. |
| realcount/x_api.py, live*.py | Owner-bound X API v2 client, snapshot store and spend ledger. |
| realcount/graph.py, rings.py, protection.py | Synthetic graph demo with look-alike groups and protection evidence. |
| web/demo | The /realcount/ demo. |
| queries | Cypher for the synthetic graph. |

## Privacy

- Follower exports, scored rows, target lists and journals stay local and are never committed.
- Public output carries counts only. Handles are masked at export and ids are dropped; export.assert_public refuses anything else.
- CI runs gitleaks on every push.

## Limits

- Scores are heuristics. No precision has been measured on a hand-labelled sample.
- Removing followers is not shown to lift reach.
- The direct X API write path in realcount live execute needs Enterprise access to the blocking endpoints.

## Documentation

- [Soft-block runner](docs/soft-block-runner.md)
- [Live mode](docs/live-mode.md): reading your own followers with your own X app.
- [Demo walkthrough](docs/demo-walkthrough.md), [follower evidence](docs/follower-evidence.md), [follower review](docs/follower-review.md), [synthetic store](docs/synthetic-store.md)
- [Agent access](docs/agent-access.md): read-only MCP access to the synthetic graph.

## Tech Stack

- **Language:** Python 3.11+
- **CLI:** [Typer](https://typer.tiangolo.com/) 0.29
- **Graph store (synthetic demo):** [Relate](https://relate.fyi) 1.4 with Cypher queries
- **Local dashboard:** [Streamlit](https://streamlit.io/) 1.67 (optional)
- **X data:** [X API v2](https://docs.x.com/x-api/introduction) over Python's http.client
- **Web demo:** HTML, CSS and JavaScript ES modules with Canvas, no framework
- **Testing:** [pytest](https://pytest.org/) 9 and the Node.js test runner
- **Secret scan:** [gitleaks](https://github.com/gitleaks/gitleaks) in GitHub Actions
- **Hosting:** static files on [Vercel](https://vercel.com/) (web/demo/vercel.json)

## License

[Apache-2.0](LICENSE)
