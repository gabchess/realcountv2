"""Neo4j Graph Data Science runner over the LOOKS_LIKE projection.

The projection holds every Account and only LOOKS_LIKE relationships, made undirected.
LOOKS_LIKE joins followers that share features from at least two families; the follower
list has no follower-to-follower follows, so communities here are look-alike groups.

  gds.wcc         connected look-alike components (bot ring candidates)
  gds.louvain     communities, run with concurrency 1 (GDS Louvain has no randomSeed)
  gds.leiden      communities with an explicit randomSeed
  gds.degree, gds.pageRank, gds.betweenness   centrality inside the look-alike graph

The projection is dropped in a finally block, including when projecting or an algorithm
fails. An empty database (no Account nodes) gives an empty Analysis. A graph with accounts
but no LOOKS_LIKE edges skips Leiden, which fails inside GDS on an edgeless graph, and gives
each account its own community, as the offline analysis does.

PageRank scores are GDS raw scores, not normalized to sum to 1: an account with no
LOOKS_LIKE edge scores 1 - damping = 0.15. The pure-Python analysis normalizes instead,
so compare PageRank ranks within one method, not scores across methods.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from .analysis import Analysis, renumber

GRAPH_PREFIX = "realcount_looks_like_"
DEFAULT_SEED = 42

PROJECT = """MATCH (source:Account)
OPTIONAL MATCH (source)-[r:LOOKS_LIKE]->(target:Account)
RETURN gds.graph.project($graph_name, source, target, {},
                         {undirectedRelationshipTypes: ['*']}) AS projection"""
DROP = "CALL gds.graph.drop($graph_name, false) YIELD graphName RETURN graphName"

WCC = """CALL gds.wcc.stream($graph_name) YIELD nodeId, componentId
RETURN gds.util.asNode(nodeId).id AS id, componentId AS value"""
LOUVAIN = """CALL gds.louvain.stream($graph_name, {concurrency: $concurrency}) YIELD nodeId, communityId
RETURN gds.util.asNode(nodeId).id AS id, communityId AS value"""
LEIDEN = """CALL gds.leiden.stream($graph_name, {randomSeed: $seed, concurrency: $concurrency})
YIELD nodeId, communityId
RETURN gds.util.asNode(nodeId).id AS id, communityId AS value"""
DEGREE = """CALL gds.degree.stream($graph_name) YIELD nodeId, score
RETURN gds.util.asNode(nodeId).id AS id, score AS value"""
PAGERANK = """CALL gds.pageRank.stream($graph_name) YIELD nodeId, score
RETURN gds.util.asNode(nodeId).id AS id, score AS value"""
BETWEENNESS = """CALL gds.betweenness.stream($graph_name) YIELD nodeId, score
RETURN gds.util.asNode(nodeId).id AS id, score AS value"""


@dataclass(frozen=True)
class Projection:
    graph_name: str
    node_count: int
    relationship_count: int


def _values(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {row["id"]: row["value"] for row in rows}


class GdsRunner:
    """Runs GDS over one Neo4jStore."""

    def __init__(self, store: Any, graph_name: str | None = None, seed: int = DEFAULT_SEED):
        self.store = store
        # A name per run, so overlapping runs never drop each other's projection.
        self.graph_name = graph_name or f"{GRAPH_PREFIX}{uuid.uuid4().hex}"
        self.seed = seed

    def project(self) -> Projection:
        rows = self.store.write(PROJECT, graph_name=self.graph_name)
        # An empty database returns one row whose projection is null.
        info = (rows[0].get("projection") if rows else None) or {}
        return Projection(self.graph_name, int(info.get("nodeCount", 0)),
                          int(info.get("relationshipCount", 0)))

    def drop(self) -> None:
        self.store.write(DROP, graph_name=self.graph_name)

    def run(self) -> Analysis:
        projected = False
        try:
            projection = self.project()
            projected = True
            if projection.node_count == 0:
                return _empty_analysis()
            name = {"graph_name": self.graph_name}
            wcc = _values(self.store.read(WCC, **name))
            louvain = _values(self.store.read(LOUVAIN, concurrency=1, **name))
            if projection.relationship_count == 0:
                leiden = {account_id: index for index, account_id in enumerate(sorted(wcc))}
            else:
                leiden = _values(self.store.read(LEIDEN, seed=self.seed, concurrency=1, **name))
            degree = _values(self.store.read(DEGREE, **name))
            pagerank = _values(self.store.read(PAGERANK, **name))
            betweenness = _values(self.store.read(BETWEENNESS, **name))
        finally:
            if projected:
                self.drop()
        return Analysis(
            method="neo4j-gds",
            component=renumber({k: int(v) for k, v in wcc.items()}),
            community=renumber({k: int(v) for k, v in leiden.items()}),
            louvain=renumber({k: int(v) for k, v in louvain.items()}),
            degree={k: int(v) for k, v in degree.items()},
            pagerank={k: float(v) for k, v in pagerank.items()},
            betweenness={k: float(v) for k, v in betweenness.items()},
        )


def _empty_analysis() -> Analysis:
    return Analysis(method="neo4j-gds", component={}, community={}, louvain={}, degree={},
                    pagerank={}, betweenness={})
