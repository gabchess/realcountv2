"""Cypher that reads a stored RealCount graph into a GraphSnapshot.

The same statements run on Relate and Neo4j. Only fixed labels and relationship types
are part of the query text; no account value is ever formatted into Cypher.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Callable

from .protocol import FEATURE_FAMILIES, Account, Edge, Feature, GraphSnapshot, GraphStoreError, Ring

Reader = Callable[..., list[dict[str, Any]]]

Q_META = "MATCH (m:DemoMeta) RETURN properties(m) AS metadata LIMIT 2"
Q_OWNER = "MATCH (m:Me) RETURN m.id AS id ORDER BY id LIMIT 2"
Q_ACCOUNTS = """MATCH (a:Account)
OPTIONAL MATCH (a)-[:MEMBER_OF]->(r:Ring)
RETURN a.id AS id, a.tier AS tier, a.engaged AS engaged, a.mutual AS mutual,
       a.verified AS verified, a.protected AS protected, a.activity_status AS activity_status,
       r.id AS ring
ORDER BY id"""
Q_PROTECTED_BY = """MATCH (a:Account)-[:PROTECTED_BY]->(rule:Rule)
RETURN a.id AS id, rule.code AS code ORDER BY id, code"""
Q_POSTS = "MATCH (p:Post) RETURN p.id AS id ORDER BY id"
Q_LOOKS_LIKE = """MATCH (a:Account)-[l:LOOKS_LIKE]->(b:Account)
RETURN a.id AS source, b.id AS target, l.family_count AS family_count
ORDER BY source, target"""
Q_MEMBERSHIPS = """MATCH (a:Account)-[:MEMBER_OF]->(r:Ring)
RETURN a.id AS source, r.id AS target ORDER BY source, target"""
Q_RINGS = "MATCH (r:Ring) RETURN r.id AS id, r.size AS size, r.pair_count AS pair_count ORDER BY id"
Q_FOLLOWS = """MATCH (a:Account)-[:FOLLOWS]->(m:Me) RETURN a.id AS source, m.id AS target
UNION
MATCH (m:Me)-[:FOLLOWS]->(a:Account) RETURN m.id AS source, a.id AS target"""
Q_ENGAGED = """MATCH (a:Account)-[:ENGAGED]->(p:Post)
RETURN a.id AS source, p.id AS target ORDER BY source, target"""


def feature_query(relation: str, label: str, key: str) -> str:
    # relation, label and key come from FEATURE_FAMILIES, never from data.
    return (f"MATCH (a:Account)-[:{relation}]->(n:{label}) "
            f"RETURN a.id AS source, n.{key} AS key ORDER BY source, key")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _bool(value: Any) -> bool:
    return bool(value) if value is not None else False


def read_snapshot(read: Reader, *, engine: str, engine_version: str, origin: str) -> GraphSnapshot:
    meta_rows = read(Q_META)
    meta = dict(meta_rows[0]["metadata"]) if len(meta_rows) == 1 else {}
    owner_rows = read(Q_OWNER)
    owner_id = owner_rows[0]["id"] if owner_rows else None

    reasons: dict[str, list[str]] = {}
    for row in read(Q_PROTECTED_BY):
        reasons.setdefault(row["id"], []).append(row["code"])

    accounts = []
    seen: set[str] = set()
    for row in read(Q_ACCOUNTS):
        account_id = row["id"]
        if not isinstance(account_id, str) or not account_id:
            raise GraphStoreError("Every account needs a nonblank string id.")
        if account_id in seen:
            raise GraphStoreError("An account belongs to more than one look-alike ring.")
        seen.add(account_id)
        accounts.append(Account(
            id=account_id, tier=row.get("tier"), engaged=_bool(row.get("engaged")),
            mutual=_bool(row.get("mutual")), verified=_bool(row.get("verified")),
            protected=_bool(row.get("protected")), activity_status=row.get("activity_status"),
            ring=row.get("ring"), protected_by=tuple(sorted(set(reasons.get(account_id, ())))),
        ))

    features: list[Feature] = []
    feature_edges: list[Edge] = []
    for relation, label, key in FEATURE_FAMILIES:
        keys: set[str] = set()
        for row in read(feature_query(relation, label, key)):
            value = row["key"]
            if value is None:
                continue
            keys.add(str(value))
            feature_edges.append(Edge(row["source"], feature_id(label, str(value)), relation))
        features.extend(Feature(label, value) for value in sorted(keys))

    return GraphSnapshot(
        engine=engine,
        engine_version=engine_version,
        origin=origin,
        owner_id=owner_id,
        accounts=tuple(sorted(accounts, key=lambda a: a.id)),
        features=tuple(features),
        rings=tuple(Ring(r["id"], int(r["size"]), int(r["pair_count"] or 0)) for r in read(Q_RINGS)),
        posts=tuple(r["id"] for r in read(Q_POSTS)),
        feature_edges=tuple(feature_edges),
        looks_like=tuple(Edge(r["source"], r["target"], "LOOKS_LIKE",
                              None if r["family_count"] is None else int(r["family_count"]))
                         for r in read(Q_LOOKS_LIKE)),
        memberships=tuple(Edge(r["source"], r["target"], "MEMBER_OF") for r in read(Q_MEMBERSHIPS)),
        follows=tuple(sorted((Edge(r["source"], r["target"], "FOLLOWS") for r in read(Q_FOLLOWS)),
                             key=lambda e: (e.source, e.target))),
        engaged=tuple(Edge(r["source"], r["target"], "ENGAGED") for r in read(Q_ENGAGED)),
        meta=meta,
    )


def feature_id(label: str, key: str) -> str:
    return f"{label}:{key}"
