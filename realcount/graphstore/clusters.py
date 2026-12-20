"""The four display clusters, as parameterized Cypher shared by Relate and Neo4j.

Groups follow the audit's display groups: engaged core (ENGAGED to a post), dormant
(tier dormant), look-alike rings (MEMBER_OF a Ring) and protected (tier protected,
which holds mutuals, verified, protected and engaged accounts kept by the guard rules).
The Cypher uses only labels and relationship types that both engines store.
"""

from __future__ import annotations

from typing import Any, Callable

from .protocol import ClusterSummary

CLUSTER_QUERIES: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    (
        "engaged_core",
        "Engaged core",
        "MATCH (a:Account)-[:ENGAGED]->(:Post) RETURN count(DISTINCT a) AS members",
        {},
    ),
    (
        "dormant_60",
        "Dormant",
        "MATCH (a:Account) WHERE a.tier = $tier RETURN count(DISTINCT a) AS members",
        {"tier": "dormant"},
    ),
    (
        "likely_bot_ring",
        "Look-alike rings",
        "MATCH (a:Account)-[:MEMBER_OF]->(:Ring) RETURN count(DISTINCT a) AS members",
        {},
    ),
    (
        "protected_mutual",
        "Protected",
        "MATCH (a:Account) WHERE a.tier = $tier RETURN count(DISTINCT a) AS members",
        {"tier": "protected"},
    ),
)


def cluster_summaries(read: Callable[..., list[dict[str, Any]]]) -> tuple[ClusterSummary, ...]:
    out = []
    for cluster_id, label, cypher, params in CLUSTER_QUERIES:
        rows = read(cypher, **params)
        members = int(rows[0]["members"]) if rows else 0
        out.append(ClusterSummary(cluster_id, label, members))
    return tuple(out)
