# The graph sits behind one GraphStore boundary (Relate 1.4 default, Neo4j 5.26 + GDS 2.13.4 adapter)

RealCount defines a single `GraphStore` protocol in `realcount/graphstore/protocol.py` with two concrete backends:

- `RelateStore` (`realcount/graphstore/relate_adapter.py`, wrapping `realcount/graph.py`): embedded Relate 1.4 (`relate-db==1.4.0`), used by default so the synthetic demo runs from one file (`data/realcount-demo.rl`) with zero server setup.
- `Neo4jStore` (`realcount/graphstore/neo4j_adapter.py`, plus `realcount/graphstore/gds.py`): optional Neo4j 5.26 + Graph Data Science (GDS) 2.13.4 adapter installed via `pip install -e ".[neo4j]"` and operated through `realcount-graphstore` (`python -m realcount.graphstore`).

`realcount/values.py` imports only Relate's value types (`Duration`, `Point`, `Temporal`, `Vector`). Callers outside `realcount/graph.py` and `realcount/graphstore/` do not import driver libraries directly.

## Why

- Relate is embedded, so local tests and the synthetic demo run from a single file without Docker or a running database server.
- Isolating storage behind `GraphStore` lets the same synthetic snapshot ingest into Neo4j 5.26, run live GDS 2.13.4 algorithms (WCC, Leiden, Degree, PageRank, Betweenness), and export the public-safe `graph.json` contract (`realcount.graph.v1`) checked by `realcount.export.assert_public`.
- The graph model links each follower to shared features: avatar, creation week, follow wave, handle shape and bio template. `LOOKS_LIKE` edges join followers that share features from at least two families, and rings are biconnected blocks of at least five such accounts.
- Follower lists give no follower-to-follower follows, so grouping runs on look-alike and shared-feature links.

The cost: maintaining parity between the embedded Relate synthetic path and the Neo4j + GDS path requires running the dedicated Neo4j CI workflow alongside the default test suite.

## Evidence

- `pyproject.toml` pins `relate-db==1.4.0` as the default dependency and exposes `neo4j = ["neo4j>=5.20,<6"]` plus the `realcount-graphstore` CLI entry point.
- `realcount/graphstore/` implements `GraphStore`, `RelateStore`, `Neo4jStore`, GDS 2.13.4 projection/algorithms (`gds.py`), and `export.py` (`realcount.graph.v1` -> `web/demo/realcount/data/graph.json`).
- `.github/workflows/neo4j-ci.yml` verifies live ingest, GDS 2.13.4 execution, and public-safe `graph.json` export against Neo4j 5.26.0 + GDS 2.13.4.
- The bundled synthetic store (`data/realcount-demo.rl`) holds 2,000 accounts, 1,185 `LOOKS_LIKE` edges, and 3 rings of 40, 25 and 15 accounts.
