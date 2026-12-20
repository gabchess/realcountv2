"""Neo4jStore: the GraphStore port on Neo4j through the official neo4j Python driver.

Driver hygiene: one driver per store, one short session per unit of work, reads through
session.execute_read and writes through session.execute_write, results consumed inside the
transaction function, and every value passed as a named parameter.

Schema loaded from a snapshot (the same model Relate stores):
  (:Account {id, tier, engaged, mutual, verified, protected, activity_status})
  (:Me {id}), (:Post {id}), (:Ring {id, size, pair_count})
  shared feature nodes (:Avatar {hash}), (:Cohort {week}), (:FollowWave {window}),
  (:Pattern {regex_id}), (:Template {id})
  (:Account)-[:FOLLOWS]->(:Me) and (:Me)-[:FOLLOWS]->(:Account) for mutuals
  (:Account)-[:LOOKS_LIKE {family_count}]->(:Account): look-alike links between followers
  that share features from at least two families. These are not follows.
  (:Account)-[:MEMBER_OF]->(:Ring), (:Account)-[:ENGAGED]->(:Post),
  (:Account)-[:PROTECTED_BY]->(:Rule {code}), and the feature relationships.
There are no follower-to-follower FOLLOWS edges.
"""

from __future__ import annotations

from importlib import metadata
import os
from typing import Any, Callable, Iterable

from .clusters import cluster_summaries
from .protocol import (FEATURE_FAMILIES, ClusterSummary, Edge, GraphSnapshot, GraphStoreError,
                       StoreLifecycle)
from .snapshot import read_snapshot

INSTALL_HINT = "Neo4j support needs the neo4j driver. Install it with pip install -e '.[neo4j]'."
BATCH = 1000

CONSTRAINTS: tuple[tuple[str, str], ...] = (
    ("account_id", "CREATE CONSTRAINT account_id IF NOT EXISTS FOR (a:Account) REQUIRE a.id IS UNIQUE"),
    ("me_id", "CREATE CONSTRAINT me_id IF NOT EXISTS FOR (m:Me) REQUIRE m.id IS UNIQUE"),
    ("post_id", "CREATE CONSTRAINT post_id IF NOT EXISTS FOR (p:Post) REQUIRE p.id IS UNIQUE"),
    ("ring_id", "CREATE CONSTRAINT ring_id IF NOT EXISTS FOR (r:Ring) REQUIRE r.id IS UNIQUE"),
    ("rule_code", "CREATE CONSTRAINT rule_code IF NOT EXISTS FOR (r:Rule) REQUIRE r.code IS UNIQUE"),
    ("avatar_hash", "CREATE CONSTRAINT avatar_hash IF NOT EXISTS FOR (n:Avatar) REQUIRE n.hash IS UNIQUE"),
    ("cohort_week", "CREATE CONSTRAINT cohort_week IF NOT EXISTS FOR (n:Cohort) REQUIRE n.week IS UNIQUE"),
    ("follow_wave_window",
     "CREATE CONSTRAINT follow_wave_window IF NOT EXISTS FOR (n:FollowWave) REQUIRE n.window IS UNIQUE"),
    ("pattern_regex_id",
     "CREATE CONSTRAINT pattern_regex_id IF NOT EXISTS FOR (n:Pattern) REQUIRE n.regex_id IS UNIQUE"),
    ("template_id", "CREATE CONSTRAINT template_id IF NOT EXISTS FOR (n:Template) REQUIRE n.id IS UNIQUE"),
)

# Labels loaded by ingest. Clearing touches only these, never other data in the database.
GRAPH_LABELS: tuple[str, ...] = (
    "Account", "Me", "Post", "Ring", "Rule", "Avatar", "Cohort", "FollowWave", "Pattern", "Template",
)
CLEAR_GRAPH = """MATCH (n) WHERE any(label IN labels(n) WHERE label IN $labels)
DETACH DELETE n"""

INDEXES: tuple[str, ...] = (
    "CREATE INDEX account_tier IF NOT EXISTS FOR (a:Account) ON (a.tier)",
)

MERGE_OWNER = "MERGE (m:Me {id: $owner_id})"
MERGE_ACCOUNTS = """UNWIND $rows AS row
MERGE (a:Account {id: row.id})
SET a.tier = row.tier, a.engaged = row.engaged, a.mutual = row.mutual,
    a.verified = row.verified, a.protected = row.protected,
    a.activity_status = row.activity_status, a.synthetic = true"""
MERGE_POSTS = "UNWIND $rows AS row MERGE (:Post {id: row.id})"
MERGE_RINGS = """UNWIND $rows AS row
MERGE (r:Ring {id: row.id}) SET r.size = row.size, r.pair_count = row.pair_count"""
MERGE_RULES = "UNWIND $rows AS row MERGE (:Rule {code: row.code})"
MERGE_PROTECTED_BY = """UNWIND $rows AS row
MATCH (a:Account {id: row.source}), (r:Rule {code: row.target})
MERGE (a)-[:PROTECTED_BY]->(r)"""
MERGE_LOOKS_LIKE = """UNWIND $rows AS row
MATCH (a:Account {id: row.source}), (b:Account {id: row.target})
MERGE (a)-[l:LOOKS_LIKE]->(b) SET l.family_count = row.family_count"""
MERGE_MEMBERSHIPS = """UNWIND $rows AS row
MATCH (a:Account {id: row.source}), (r:Ring {id: row.target})
MERGE (a)-[:MEMBER_OF]->(r)"""
MERGE_FOLLOWS_OWNER = """UNWIND $rows AS row
MATCH (a:Account {id: row.source}), (m:Me {id: row.target})
MERGE (a)-[:FOLLOWS]->(m)"""
MERGE_OWNER_FOLLOWS = """UNWIND $rows AS row
MATCH (m:Me {id: row.source}), (a:Account {id: row.target})
MERGE (m)-[:FOLLOWS]->(a)"""
MERGE_ENGAGED = """UNWIND $rows AS row
MATCH (a:Account {id: row.source}), (p:Post {id: row.target})
MERGE (a)-[:ENGAGED]->(p)"""


def feature_merge(relation: str, label: str, key: str) -> tuple[str, str]:
    # Schema constants from FEATURE_FAMILIES only.
    nodes = f"UNWIND $rows AS row MERGE (:{label} {{{key}: row.key}})"
    edges = (f"UNWIND $rows AS row MATCH (a:Account {{id: row.source}}), (n:{label} {{{key}: row.key}}) "
             f"MERGE (a)-[:{relation}]->(n)")
    return nodes, edges


def load_driver_module():
    try:
        import neo4j
    except ImportError as exc:
        raise ImportError(INSTALL_HINT) from exc
    return neo4j


def neo4j_version() -> str:
    try:
        return metadata.version("neo4j")
    except metadata.PackageNotFoundError:
        return "unknown"


def config_from_env(environ: dict[str, str] | None = None) -> tuple[str, str, str]:
    env = os.environ if environ is None else environ
    uri = env.get("NEO4J_URI", "bolt://localhost:7687")
    user = env.get("NEO4J_USER") or env.get("NEO4J_USERNAME") or "neo4j"
    password = env.get("NEO4J_PASSWORD")
    if not password:
        raise GraphStoreError("Set NEO4J_PASSWORD (and optionally NEO4J_URI, NEO4J_USER).")
    return uri, user, password


def _batches(rows: list[dict[str, Any]], size: int = BATCH) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


def _edge_rows(edges: Iterable[Edge]) -> list[dict[str, Any]]:
    return [{"source": e.source, "target": e.target, "family_count": e.family_count} for e in edges]


class Neo4jStore(StoreLifecycle):
    """GraphStore backed by a Neo4j database."""

    engine = "Neo4j"

    def __init__(self, uri: str | None = None, user: str | None = None, password: str | None = None,
                 *, database: str | None = None, driver: Any = None):
        self.database = database or os.environ.get("NEO4J_DATABASE") or None
        if driver is not None:
            self._driver = driver
            return
        neo4j = load_driver_module()
        if uri is None or password is None:
            env_uri, env_user, env_password = config_from_env()
            uri = uri or env_uri
            user = user or env_user
            password = password or env_password
        self._driver = neo4j.GraphDatabase.driver(uri, auth=(user or "neo4j", password))

    @classmethod
    def from_env(cls) -> "Neo4jStore":
        return cls()

    def _release(self) -> None:
        self._driver.close()

    def _session(self):
        return self._driver.session(database=self.database) if self.database else self._driver.session()

    def _run(self, kind: str, cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        self._check_open()

        def work(tx):
            return [record.data() for record in tx.run(cypher, params)]

        with self._session() as session:
            runner: Callable = session.execute_read if kind == "read" else session.execute_write
            return runner(work)

    def read(self, cypher: str, /, **params: Any) -> list[dict[str, Any]]:
        return self._run("read", cypher, params)

    def write(self, cypher: str, /, **params: Any) -> list[dict[str, Any]]:
        return self._run("write", cypher, params)

    def write_all(self, statements: list[tuple[str, dict[str, Any]]]) -> None:
        """Run several writes in one transaction, so they all commit or none do."""
        self._check_open()

        def work(tx):
            for cypher, params in statements:
                list(tx.run(cypher, params))

        with self._session() as session:
            session.execute_write(work)

    def ensure_schema(self) -> None:
        for _, statement in CONSTRAINTS:
            self.write(statement)
        for statement in INDEXES:
            self.write(statement)

    def ingest(self, snapshot: GraphSnapshot, *, replace: bool = True) -> dict[str, int]:
        """Load a synthetic snapshot with MERGE, in one transaction.

        By default the previous RealCount graph is cleared first, in the same transaction,
        so loading a smaller snapshot leaves no stale accounts or edges, and a failed load
        rolls back to the previous graph. With replace=False the snapshot is merged into
        the stored graph instead.
        """
        snapshot.require_synthetic()
        self.ensure_schema()
        statements: list[tuple[str, dict[str, Any]]] = []
        if replace:
            statements.append((CLEAR_GRAPH, {"labels": list(GRAPH_LABELS)}))
        if snapshot.owner_id:
            statements.append((MERGE_OWNER, {"owner_id": snapshot.owner_id}))
        accounts = [{"id": a.id, "tier": a.tier, "engaged": a.engaged, "mutual": a.mutual,
                     "verified": a.verified, "protected": a.protected,
                     "activity_status": a.activity_status} for a in snapshot.accounts]
        statements += [(MERGE_ACCOUNTS, {"rows": b}) for b in _batches(accounts)]
        statements += [(MERGE_POSTS, {"rows": b})
                       for b in _batches([{"id": p} for p in snapshot.posts])]
        statements += [(MERGE_RINGS, {"rows": b}) for b in _batches(
            [{"id": r.id, "size": r.size, "pair_count": r.pair_count} for r in snapshot.rings])]
        codes = sorted({code for a in snapshot.accounts for code in a.protected_by})
        if codes:
            statements.append((MERGE_RULES, {"rows": [{"code": c} for c in codes]}))
            statements.append((MERGE_PROTECTED_BY, {"rows": [
                {"source": a.id, "target": c}
                for a in snapshot.accounts for c in a.protected_by]}))

        by_family: dict[str, list[Edge]] = {}
        for edge in snapshot.feature_edges:
            by_family.setdefault(edge.kind, []).append(edge)
        keys = {(f.family, f.key) for f in snapshot.features}
        for relation, label, key in FEATURE_FAMILIES:
            node_stmt, edge_stmt = feature_merge(relation, label, key)
            statements += [(node_stmt, {"rows": b}) for b in _batches(
                [{"key": k} for fam, k in sorted(keys) if fam == label])]
            prefix = f"{label}:"
            rows = [{"source": e.source, "key": e.target[len(prefix):]}
                    for e in by_family.get(relation, ())]
            statements += [(edge_stmt, {"rows": b}) for b in _batches(rows)]

        for statement, edges in ((MERGE_LOOKS_LIKE, snapshot.looks_like),
                                 (MERGE_MEMBERSHIPS, snapshot.memberships),
                                 (MERGE_ENGAGED, snapshot.engaged)):
            statements += [(statement, {"rows": b}) for b in _batches(_edge_rows(edges))]
        to_owner = [e for e in snapshot.follows if e.target == snapshot.owner_id]
        from_owner = [e for e in snapshot.follows if e.source == snapshot.owner_id]
        for statement, edges in ((MERGE_FOLLOWS_OWNER, to_owner), (MERGE_OWNER_FOLLOWS, from_owner)):
            statements += [(statement, {"rows": b}) for b in _batches(_edge_rows(edges))]
        self.write_all(statements)
        return {
            "accounts": len(snapshot.accounts),
            "looks_like": len(snapshot.looks_like),
            "features": len(snapshot.features),
            "rings": len(snapshot.rings),
        }

    def snapshot(self) -> GraphSnapshot:
        components = self.read("CALL dbms.components() YIELD versions RETURN versions[0] AS version")
        version = components[0]["version"] if components else neo4j_version()
        return read_snapshot(self.read, engine=self.engine, engine_version=str(version),
                             origin="neo4j")

    def clusters(self) -> tuple[ClusterSummary, ...]:
        return cluster_summaries(self.read)
