# realcountv2

> Open-source follower audit for X. It scores every follower with Python heuristics, and changes nothing until the owner approves a list.

The counts below come from my own account (@gabe_onchain, 17 Dec 2026), which had 5,235 followers:

| Count | What it is |
| --- | --- |
| 3,011 | Last post 60 or more days ago, or never posted. |
| 593 | Likely bots (two or more signal types at once). |
| 585 | Match both rules and count once. |
| 3,019 | Flagged: 3,011 + 593 - 585. |
| 2,216 | Not flagged: 5,235 - 3,019. |
| 2,565 | Approved removal: the list I froze by hand. |
| 454 | Flagged, kept: 3,019 - 2,565. Of these, 453 are mutual, verified or protected, and 1 was removed in the pre-run test. |

The demo in [web/demo](web/demo) is built to be served at gabeonchain.com/realcount. It uses aggregate and synthetic data and needs no login.

## Before you start

- Python 3.11 or later, with pip.
- Node.js 22 or later, only for the demo tests.
- gitleaks, only if you install the pre-commit hook.

```bash
python3 --version
node --version
```

For the synthetic demo and the web demo: no environment variables to set.

For live reads with your own X app, set two OAuth 2.0 user tokens in the environment:

- `REALCOUNT_X_READ_USER_TOKEN`: scopes `tweet.read users.read follows.read block.read`, from your X developer console.
- `REALCOUNT_X_WRITE_USER_TOKEN`: scopes `tweet.read users.read block.write`, for the owner check before writes.

## Getting started

```bash
# 1. Clone and enter the repository
git clone https://github.com/gabchess/realcountv2.git
cd realcountv2

# 2. Install the package and its test tools
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,ui]"

# 3. Build the synthetic graph of 2,000 followers
realcount demo --database data/realcount-demo.rl

# 4. Print the report
realcount report --database data/realcount-demo.rl
```

When it works, step 3 prints a JSON line with `"action"` set to `"created"` or `"reused"`, and step 4 prints the follower tiers, look-alike groups and protection evidence for the synthetic graph.

## Usage

Score a follower snapshot. A snapshot is X API v2 user rows: `{"fetched_at", "users", "posts"}`. Get it from your own app with `realcount live ingest`, or from any client that returns the same fields.

```bash
realcount live estimate --followers 5000
realcount pipeline audit score snapshot.json --out-dir runs/2026-12-17
```

The second command writes `scored.json`, `candidates.csv` and `summary.json`, all 0600. `candidates.csv` lists flagged accounts whose mutual, verified and protected fields are all observed and false. An account with a missing or null guard field is kept.

Run an approved list:

```bash
realcount pipeline run freeze runs/r1 approved.csv --approve 2565
realcount pipeline run next runs/r1
realcount pipeline run record runs/r1 1 block OK '{"data":{"blocking":true}}' --wait
realcount pipeline run stats runs/r1
```

`approved.csv` needs the columns `id`, `username`, `mutual`, `verified` and `protected`, and freeze refuses any row whose guard columns are missing or not false. `next` exits 3 when the run is stopped and 4 when it is done. `record` exits 5 at the 24-hour daily cap and 8 when the connector skipped the call in the same cell. After a stop, `next` still hands out the unblock of an account that is blocked, and `record` still journals the outcome of a write that was in flight. See [docs/soft-block-runner.md](docs/soft-block-runner.md).

## How it works

1. **Read.** X API v2, read-only: followers with profile fields, public counts, connection status and the most recent post expansion.
2. **Score.** [realcount/signals.py](realcount/signals.py) flags activity, avatar, bio, handle, follow counts and account age. Scores are heuristics.
3. **Approval gate.** The owner reviews the candidates and freezes the list with a typed count. Mutual, verified and protected accounts are refused, and so are accounts whose guard fields are unknown.
4. **Approved removal.** Paced, with 30 to 40 s between accounts, only from the frozen list. A 403 or 401, a lock or a challenge stops the run. A 429 backs off until its reset, and three 429s in a row stop the run. A failed unblock is retried up to 3 times, then the run stops with the account flagged.
5. **Journal.** One JSONL line per write. A STOP file halts the run. Run files are 0600 and can be purged after 30 days.
6. **Clean census.** Followers not flagged, plus the flagged ones you kept.

The runner does not call X itself. It tells the caller the next write and journals the response.

## Scripts

| Command | What it does |
| --- | --- |
| `pip install -e ".[dev,ui]"` | Installs RealCount with pytest and Streamlit. |
| `realcount demo --database data/realcount-demo.rl` | Builds or reuses the synthetic graph. |
| `realcount report --database data/realcount-demo.rl` | Prints tiers, groups and protection evidence. |
| `pytest` | Runs the Python tests. |
| `realcount live estimate --followers 5000` | Estimates read cost before any request. |
| `realcount live audit --owner-id 101` | Scores the stored snapshot and prints aggregate counts. |
| `realcount pipeline audit score snapshot.json --out-dir runs/r1` | Scores a snapshot file and writes candidates. |
| `realcount pipeline run freeze runs/r1 approved.csv --approve N` | Freezes the approved list once. |
| `realcount pipeline export web web/demo/realcount/data --owner gabe_onchain --summary runs/r1/summary.json --approved 2565` | Writes masked, id-free JSON for the demo. |
| `python scripts/make_web_demo.py --check` | Fails if the demo's synthetic data or parity fixture is stale. |
| `cd web/demo && npm test` | Runs the demo tests, including scorer parity with Python. |

## Layout

| Folder | Holds |
| --- | --- |
| `.githooks/` | The gitleaks pre-commit hook. |
| `.github/` | GitHub Actions workflows: synthetic audit, web demo tests and secret scan. |
| `data/` | The bundled synthetic graph `realcount-demo.rl`. |
| `docs/` | Guides for the runner, live mode, the synthetic store and agent access. |
| `prompts/` | Example prompts for querying the synthetic graph. |
| `queries/` | Cypher queries for the synthetic graph. |
| `realcount/` | The Python package: scorer, audit, runner, export, X client and graph tools. |
| `scripts/` | `make_demo.py` and `make_web_demo.py`. |
| `tests/` | Python tests and the scoring parity fixture. |
| `web/` | The static demo in `web/demo`, served at /realcount/. |

## Privacy

- Follower exports, scored rows, target lists and journals stay local and are never committed.
- Public output carries counts only. Handles are masked at export and ids are dropped; `export.assert_public` refuses anything else.
- CI runs gitleaks on every push.

## Limits

- Scores are heuristics. No precision has been measured on a hand-labelled sample.
- The direct X API write path in `realcount live execute` needs Enterprise access to the blocking endpoints.

## Following (>30d inactive) cleanup

RealCount also includes a dedicated Following audit and unfollow lane for accounts you follow that have been inactive for more than 30 days (configurable via `--inactive-days`):

- **Classify & audit (read-only):** `realcount pipeline following audit snapshot.json --out-dir /tmp/following-audit`
  - Classifies accounts into `active` (`<=30d`), `inactive_post` (`31_90`, `91_180`, `181_365`, `365plus`), `zero_tweet`, and `unresolved_post`.
  - Configurable guardrails (`--protect-mutuals/--no-protect-mutuals`, `--protect-verified`, `--protect-protected`) fail closed when fields are unobserved.
- **Freeze & run (dry-run default):**
  - `realcount pipeline following freeze /tmp/following-run /tmp/following-audit/candidates.csv --approve N` (guardrails are applied at audit time, not at freeze time; review the list first)
  - `realcount pipeline following run /tmp/following-run --owner-id <ID>` (dry-run by default; pass `--live` with an OAuth 2.0 user token having `follows.write` scope to call `DELETE /2/users/:source_user_id/following/:target_user_id`, 50/15min per user, separate rate-limit bucket from `blocking`).
  - Handles HTTP `429` backoff, clean `--daily-cap` exit for multi-day resume, and immediate hard-stop (`STOP` kill switch) on `401`/`403`/lock/challenge.
  - `--daily-cap` counts every DELETE attempt journaled on the current UTC day, across invocations. `STOP` is rechecked before every write, including after a backoff sleep. Transient failures (transport, `5xx`) are retried with pacing; if they persist the run stops without marking the target failed.
- **Masked web export:** `realcount pipeline following export web/demo/realcount/data --owner <handle> --summary ... --run-dir ...` (enforces `export.assert_public`).

## Tech Stack

- **Language:** Python 3.11+
- **CLI:** [Typer](https://typer.tiangolo.com/) 0.29
- **Graph store (synthetic demo):** [Relate](https://relate.fyi) 1.4 with Cypher queries
- **Agent access:** Relate MCP server over stdio, read-only, with the Codex config in [codex-mcp.example.toml](codex-mcp.example.toml)
- **Spend ledger:** SQLite (Python `sqlite3`)
- **Local dashboard:** [Streamlit](https://streamlit.io/) 1.67 (optional)
- **X data:** [X API v2](https://docs.x.com/x-api/introduction) over Python's http.client
- **Web demo:** HTML, CSS and JavaScript ES modules with Canvas, no framework
- **Testing:** [pytest](https://pytest.org/) 9 and the Node.js test runner
- **CI:** GitHub Actions
- **Secret scan:** [gitleaks](https://github.com/gitleaks/gitleaks) in GitHub Actions
- **Hosting:** static files on [Vercel](https://vercel.com/) (web/demo/vercel.json)

## License

[Apache-2.0](LICENSE)
