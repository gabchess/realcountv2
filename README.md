# realcountv2

> Open-source follower audit for X. It scores each follower in Python from X API v2 reads, flags accounts that went quiet or look like bots, and changes nothing until I approve a list. The synthetic demo stores its followers as a graph you can query in Cypher on embedded Relate 1.4 or Neo4j 5.26 + Graph Data Science 2.13.4.

The counts below come from my own account (@gabe_onchain, 17 Dec 2026), which had 5,235 followers:

| Count | What it is |
| --- | --- |
| 3,011 | Last post 60 or more days ago, or never posted. |
| 593 | Likely bots (two or more signal types at once). |
| 585 | Match both rules and count once. |
| 3,019 | Flagged: 3,011 plus 593, minus 585. |
| 2,216 | Not flagged: 5,235 minus 3,019. |
| 2,565 | Approved removal: the list I froze by hand. |
| 454 | Flagged, kept: 3,019 minus 2,565 (453 mutual, verified or protected, plus 1 removed in the pre-run test). |

Removal complete (22 Dec 2026): 2,563 / 2,565 (99.92%) removed, 497 soft-blocked and 2,066 left blocked; 2 skipped, 0 remaining.

![RealCount v2 architecture: five stages from follower snapshot to Neo4j + Cypher graph evidence, approval gate, and paced removal](docs/assets/realcount-v2-architecture.svg)

The graph side of the synthetic demo links each follower to what it shares with the others: its avatar, creation week, follow wave, handle shape and bio template (`HAS_AVATAR`, `CREATED_IN`, `ARRIVED_IN`, `HANDLE_SHAPE`, `BIO_TEMPLATE`). `realcount/rings.py` joins followers that share features from 2 or more of those families into look-alike pairs (`LOOKS_LIKE`) and groups (`MEMBER_OF`), and `realcount/protection.py` marks followers as protected on the synthetic graph when they have graph evidence such as an `ENGAGED` link to one of my posts. The Cypher files in [queries/](queries) read those links back: the tier counts, the largest group, its members, shared bio templates and engaged followers that carry flags.

Out of the box, the synthetic demo runs on embedded `relate-db==1.4.0` (`data/realcount-demo.rl`) with zero server setup. For Neo4j 5.26 + Graph Data Science (GDS) 2.13.4, `realcount/graphstore/` implements the `GraphStore` boundary with both `RelateStore` and `Neo4jStore` behind the `realcount-graphstore` CLI (`pip install -e ".[neo4j]"`), verified in [`.github/workflows/neo4j-ci.yml`](.github/workflows/neo4j-ci.yml). It ingests the synthetic graph over Bolt, runs GDS WCC, Leiden, Degree, PageRank and Betweenness on the `LOOKS_LIKE` projection, and exports the public-safe `web/demo/realcount/data/graph.json` payload.

I'm writing up the graph side in a blog post, "How I used Neo4j to cheat X's algorithm".

The demo in [web/demo](web/demo) is built to be served at gabeonchain.com/realcount. It uses aggregate and synthetic data and needs no login.

## Before you start

- Python 3.11 or later, with pip.
- Node.js 22 or later, only for the demo tests.
- Neo4j 5.26 + GDS 2.13.4 (optional), only if you run the Neo4j adapter via `pip install -e ".[neo4j]"`.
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

`approved.csv` needs the columns `id`, `username`, `mutual`, `verified` and `protected`, and freeze refuses any row whose guard columns are missing or not false. `next` exits 3 when the run is stopped and 4 when it is done. See [docs/removal-runner.md](docs/removal-runner.md) for the full state machine and recovery semantics.

Audit the accounts you follow that have been inactive for more than 30 days (change it with `--inactive-days`):

```bash
realcount pipeline following audit snapshot.json --out-dir following-audit
realcount pipeline following freeze following-run following-audit/candidates.csv --approve N
realcount pipeline following run following-run --owner-id ID
```

The audit sorts accounts into active (30 days or less), inactive by post age, zero posts and unresolved post. By default the audit keeps mutuals off the list, and `--protect-verified` and `--protect-protected` add verified and protected accounts. Each guardrail that is on keeps an account when its guard field is unobserved. The guardrails apply at audit time, so review the list before you freeze it. `run` is a dry run unless you pass `--live` with a `follows.write` token.

Export the synthetic graph for the web demo (from embedded Relate by default, or from Neo4j + GDS 2.13.4 after installing `pip install -e ".[neo4j]"`):

```bash
realcount-graphstore export --out web/demo/realcount/data/graph.json
realcount-graphstore ingest --uri bolt://localhost:7687
realcount-graphstore export --from neo4j --uri bolt://localhost:7687 --out web/demo/realcount/data/graph.json
```

## How it works

1. **Read.** X API v2, read-only: followers with profile fields, public counts, connection status and the most recent post expansion.
2. **Score.** [realcount/signals.py](realcount/signals.py) flags activity, avatar, bio, handle, follow counts and account age. Scores are heuristics.
3. **Group.** On the synthetic graph, [realcount/bios.py](realcount/bios.py) matches near-duplicate bios, [realcount/rings.py](realcount/rings.py) builds look-alike groups from shared features, and [realcount/graphstore/](realcount/graphstore) runs community and centrality analysis on Relate or Neo4j 5.26 + GDS 2.13.4.
4. **Approval gate.** I review the candidates and freeze the list with a typed count. Mutual, verified and protected accounts are refused, and so are accounts whose guard fields are unknown.
5. **Approved removal.** Paced, only from the frozen list. Any 429, 403 or 401, a lock or a challenge stops the run.
6. **Journal.** One JSONL line per write. A STOP file halts the run. Run files are 0600 and can be deleted after 30 days.
7. **Clean census.** Followers not flagged, plus the flagged ones I kept.

The runner does not call X itself. It tells the caller the next write and journals the response.

The Following lane runs the same way for accounts I follow: a read-only audit, my frozen list, then unfollows that stay dry runs until `--live`. It handles 429 backoff, exits cleanly at `--daily-cap` so a run can resume the next day, and stops on 401, 403, a lock or a challenge. The daily cap counts every DELETE attempt journaled on the current UTC day, across invocations.

## Scripts

| Command | What it does |
| --- | --- |
| `pip install -e ".[dev,ui]"` | Installs RealCount with pytest and Streamlit. |
| `pip install -e ".[neo4j]"` | Adds the Neo4j 5.26 + GDS 2.13.4 Python driver. |
| `realcount demo --database data/realcount-demo.rl` | Builds or reuses the synthetic graph. |
| `realcount report --database data/realcount-demo.rl` | Prints tiers, groups and protection evidence. |
| `realcount-graphstore export --out web/demo/realcount/data/graph.json` | Exports the public-safe synthetic graph for the web demo. |
| `pytest` | Runs the Python tests. |
| `realcount live estimate --followers 5000` | Estimates read cost before any request. |
| `realcount live audit --owner-id 101` | Scores the stored snapshot and prints aggregate counts. |
| `realcount pipeline audit score snapshot.json --out-dir runs/r1` | Scores a snapshot file and writes candidates. |
| `realcount pipeline run freeze runs/r1 approved.csv --approve N` | Freezes the approved list once. |
| `realcount pipeline following audit snapshot.json --out-dir following-audit` | Sorts the accounts you follow by how long they have been inactive. |
| `realcount pipeline following export web/demo/realcount/data --owner gabe_onchain --summary following-audit/summary.json` | Writes the masked Following JSON for the demo. |
| `python scripts/make_web_demo.py --check` | Fails if the demo's synthetic data, graph payload or parity fixture is stale or leaks data. |
| `cd web/demo && npm test` | Runs the demo tests, including scorer parity with Python. |
| `cd web/demo && npm run ds:validate` | Validates the demo stylesheets and HTML against the design tokens. |

## Layout

| Folder | Holds |
| --- | --- |
| `.githooks/` | The gitleaks pre-commit hook. |
| `.github/` | GitHub Actions workflows: synthetic audit, Neo4j + GDS CI, web demo tests and secret scan. |
| `data/` | The bundled synthetic graph `realcount-demo.rl`. |
| `docs/` | Guides for the runner, live mode, the synthetic store, read-only graph access, ADRs and architecture diagrams. |
| `prompts/` | Example prompts for querying the synthetic graph. |
| `queries/` | Cypher queries for the synthetic graph. |
| `realcount/` | The Python package: scorer, audit, runner, export, X client and `graphstore/` (Relate + Neo4j/GDS). |
| `scripts/` | `make_demo.py` and `make_web_demo.py`. |
| `tests/` | Python tests and the scoring parity fixture. |
| `web/` | The static demo in `web/demo`, served at /realcount/. |

## Privacy

- Follower exports, scored rows, target lists and journals stay local and are never committed.
- Public output carries counts only. Handles are masked at export and ids are dropped; `export.assert_public` refuses anything else.
- CI runs gitleaks on every push.

## Limits

- Scores are heuristics. No precision has been measured on a hand-labelled sample.

## Tech Stack

- **Language:** [Python 3.11+](https://www.python.org/)
- **CLI:** [Typer](https://typer.tiangolo.com/) 0.29
- **Graph store:** [Neo4j](https://neo4j.com/) 5.26 + [Graph Data Science](https://neo4j.com/docs/graph-data-science/current/) 2.13.4 via `realcount/graphstore/` (optional `.[neo4j]` extra, verified in [`.github/workflows/neo4j-ci.yml`](.github/workflows/neo4j-ci.yml)), with embedded Relate 1.4 (`relate-db==1.4.0`) and Cypher queries as the zero-setup synthetic demo default
- **Read-only graph access:** Relate MCP server over stdio, with the Codex config in [codex-mcp.example.toml](codex-mcp.example.toml)
- **Spend ledger:** [SQLite](https://www.sqlite.org/) (Python `sqlite3`)
- **Local dashboard:** [Streamlit](https://streamlit.io/) 1.67 (optional)
- **X data:** [X API v2](https://docs.x.com/x-api/introduction) over Python's `http.client`
- **Web demo:** HTML, CSS and JavaScript ES modules with Canvas and SVG, no framework
- **Testing:** [pytest](https://pytest.org/) 9 and the Node.js test runner
- **CI:** [GitHub Actions](https://github.com/features/actions)
- **Secret scan:** [gitleaks](https://github.com/gitleaks/gitleaks) in GitHub Actions
- **Hosting:** static files on [Vercel](https://vercel.com/) (`web/demo/vercel.json`)

## License

[Apache-2.0](LICENSE)
