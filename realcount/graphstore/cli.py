"""realcount-graphstore: copy a synthetic Relate store into Neo4j, run GDS, export graph.json.

  python -m realcount.graphstore ingest [--database data/realcount-demo.rl]
  python -m realcount.graphstore analyze [--offline] [--database PATH]
  python -m realcount.graphstore export --out graph.json [--from relate|neo4j] [--database PATH]

Neo4j connection comes from NEO4J_URI, NEO4J_USER (or NEO4J_USERNAME) and NEO4J_PASSWORD.
Only synthetic stores are copied or exported.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .analysis import analyze
from .export import COMMUNITY_METHOD, build_graph_json, write_graph_json
from .protocol import GraphStoreError

DEFAULT_DATABASE = Path("data/realcount-demo.rl")


def _relate(database: Path):
    from .relate_adapter import RelateStore
    return RelateStore(database)


def _neo4j():
    from .neo4j_adapter import Neo4jStore
    return Neo4jStore.from_env()


def _offline(snapshot):
    return analyze((a.id for a in snapshot.accounts),
                   ((e.source, e.target) for e in snapshot.looks_like))


def _summary(analysis) -> dict:
    linked = [n for n, d in analysis.degree.items() if d > 0]
    sizes: dict[int, int] = {}
    for node in linked:
        sizes[analysis.component[node]] = sizes.get(analysis.component[node], 0) + 1
    return {
        "method": analysis.method,
        "accounts": len(analysis.degree),
        "accounts_with_looks_like": len(linked),
        "linked_components": sorted(sizes.values(), reverse=True),
        "community_method": COMMUNITY_METHOD[analysis.method],
        "communities_linked": len({analysis.community[n] for n in linked}),
        "louvain_communities_linked": len({analysis.louvain[n] for n in linked}),
    }


def cmd_ingest(args) -> int:
    with _relate(args.database) as source:
        snapshot = source.snapshot()
    snapshot.require_synthetic()
    with _neo4j() as target:
        counts = target.ingest(snapshot, replace=not args.no_replace)
        clusters = target.clusters()
    print(json.dumps({"ingested": counts,
                      "clusters": {c.id: c.members for c in clusters}}, indent=2))
    return 0


def cmd_analyze(args) -> int:
    if args.offline:
        with _relate(args.database) as source:
            result = _offline(source.snapshot())
    else:
        from .gds import GdsRunner
        with _neo4j() as store:
            result = GdsRunner(store, seed=args.seed).run()
    print(json.dumps(_summary(result), indent=2))
    return 0


def cmd_export(args) -> int:
    if args.source == "neo4j":
        from .gds import GdsRunner
        with _neo4j() as store:
            snapshot = store.snapshot()
            result = _offline(snapshot) if args.offline else GdsRunner(store, seed=args.seed).run()
    else:
        with _relate(args.database) as store:
            snapshot = store.snapshot()
        result = _offline(snapshot)
    payload = build_graph_json(snapshot, result, max_accounts=args.max_accounts)
    write_graph_json(args.out, payload)
    print(json.dumps({"out": Path(args.out).name, "nodes": len(payload["nodes"]),
                      "edges": len(payload["edges"]), "analysis": payload["analysis"]["method"]}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="realcount-graphstore", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="copy a synthetic Relate store into Neo4j")
    ingest.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    ingest.add_argument("--no-replace", action="store_true",
                        help="merge into the stored graph instead of clearing it first")
    ingest.set_defaults(func=cmd_ingest)

    run = sub.add_parser("analyze", help="run GDS on the LOOKS_LIKE projection in Neo4j")
    run.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    run.add_argument("--offline", action="store_true", help="use the pure-Python analysis instead")
    run.add_argument("--seed", type=int, default=42)
    run.set_defaults(func=cmd_analyze)

    export = sub.add_parser("export", help="write graph.json for the web demo")
    export.add_argument("--database", type=Path, default=DEFAULT_DATABASE)
    export.add_argument("--from", dest="source", choices=("relate", "neo4j"), default="relate")
    export.add_argument("--offline", action="store_true",
                        help="with --from neo4j, analyze in Python instead of GDS")
    export.add_argument("--max-accounts", type=int, default=400)
    export.add_argument("--seed", type=int, default=42)
    export.add_argument("--out", type=Path, required=True)
    export.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (GraphStoreError, ImportError, ValueError, OSError, *_driver_errors()) as exc:
        print(f"error: {_message(exc)}", file=sys.stderr)
        return 2


def _driver_errors() -> tuple[type[BaseException], ...]:
    """Neo4j driver errors, or nothing when the optional neo4j driver is not installed."""
    try:
        from neo4j.exceptions import DriverError, Neo4jError
    except ImportError:
        return ()
    return (Neo4jError, DriverError)


def _message(exc: BaseException) -> str:
    text = str(exc) or type(exc).__name__
    if "gds." in text and ("not available" in text or "no procedure" in text.lower()):
        return f"{text} (the Neo4j Graph Data Science plugin is not installed)"
    return text


if __name__ == "__main__":
    raise SystemExit(main())
