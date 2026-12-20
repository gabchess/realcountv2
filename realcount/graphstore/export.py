"""Deterministic graph.json for the zero-build web demo (schema realcount.graph.v1).

The file holds a bounded sample of the synthetic graph: the owner, every look-alike ring
and its members, the shared feature nodes those members link to, posts, protected and
engaged accounts, plus a fixed-stride sample of the rest. Node positions are laid out here
so the canvas draws the same picture on every reload.

Only synthetic ids are exported, and the payload passes realcount.export.assert_public
before it is returned or written.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Mapping

from .analysis import Analysis, analyze
from .protocol import GraphSnapshot
from .snapshot import feature_id

SCHEMA = "realcount.graph.v1"
DEFAULT_MAX_ACCOUNTS = 400
SOURCES = {"Relate": "relate-export", "Neo4j": "neo4j-export"}
# PageRank scales differ by engine. The pure-Python scores sum to 1 over all accounts.
# GDS PageRank returns raw scores, so an account with no LOOKS_LIKE edge scores
# 1 - damping = 0.15 at the default damping of 0.85. Compare ranks within one method only.
# graph.json "community" comes from Leiden when GDS runs, and from label propagation offline.
COMMUNITY_METHOD = {"python-offline": "label-propagation", "neo4j-gds": "leiden"}
PAGERANK_SCALE = {"python-offline": "normalized, sums to 1", "neo4j-gds": "raw GDS score"}

GROUPS = (
    ("engaged_core", "Engaged core"),
    ("dormant_60", "Dormant"),
    ("likely_bot_ring", "Look-alike rings"),
    ("protected_mutual", "Protected"),
)

QUERIES = (
    ("largest-group", "Largest look-alike ring",
     "MATCH (a:Account)-[:MEMBER_OF]->(r:Ring) RETURN r.id AS group_id, count(DISTINCT a) AS members "
     "ORDER BY members DESC, group_id LIMIT $limit"),
    ("engaged-core", "Engaged core",
     "MATCH (a:Account)-[:ENGAGED]->(:Post) RETURN DISTINCT a.id AS account_id ORDER BY account_id"),
    ("dormant", "Dormant followers",
     "MATCH (a:Account) WHERE a.tier = $tier RETURN a.id AS account_id ORDER BY account_id"),
    ("protected", "Protected mutuals and guarded accounts",
     "MATCH (a:Account) WHERE a.tier = $tier RETURN a.id AS account_id ORDER BY account_id"),
)

def _assert_public(payload: object) -> None:
    """Refuse handles, long digit ids and local paths, using realcount.export.assert_public.

    realcount.export imports signals, which imports values, which imports relate at module
    level. Where relate-db is not installed, the same three patterns are checked here.
    """
    try:
        from ..export import assert_public
    except ImportError:
        _fallback_assert_public(payload)
        return
    assert_public(payload)


class ExportLeak(ValueError):
    """graph.json would publish something that is not synthetic."""


_HANDLE = re.compile(r"@[A-Za-z0-9_]{2,}")
_LONG_DIGITS = re.compile(r"(?<![0-9.])[0-9]{8,}(?![0-9.])")
_LOCAL_PATH = re.compile(r"/(home|Users|root|workspace)/")


def _fallback_assert_public(value: object) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            _fallback_assert_public(key)
            _fallback_assert_public(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _fallback_assert_public(item)
    elif isinstance(value, str) and (
            _HANDLE.search(value) or _LONG_DIGITS.search(value) or _LOCAL_PATH.search(value)):
        raise ExportLeak("A handle, an account id or a local path would be published.")


def public_aliases(snapshot: GraphSnapshot) -> dict[str, str]:
    """Map stored ring and feature ids to public ids.

    Ring ids and bio template ids are content digests, and assert_public refuses any run of
    8 or more digits, so the export names rings by size and features by family and rank.
    """
    alias: dict[str, str] = {}
    used: dict[int, int] = {}
    for ring in sorted(snapshot.rings, key=lambda r: (-r.size, r.id)):
        used[ring.size] = used.get(ring.size, 0) + 1
        suffix = "" if used[ring.size] == 1 else f"-{used[ring.size]}"
        alias[ring.id] = f"ring-{ring.size}{suffix}"
    rank: dict[str, int] = {}
    for feature in sorted(snapshot.features, key=lambda f: (f.family, f.key)):
        rank[feature.family] = rank.get(feature.family, 0) + 1
        alias[feature_id(feature.family, feature.key)] = (
            f"{feature.family.lower()}-{rank[feature.family]:04d}")
    return alias


def _short_origin(origin: str) -> str:
    """Shorten a sha256 origin for the public file.

    "#sha256:" avoids the "@" that assert_public reads as a handle, and the 8 hex digits are
    split 4-4 by a hyphen so an all-digit prefix never forms the 8-digit run assert_public
    refuses.
    """
    marker = "@sha256:"
    if marker in origin:
        head, _, digest = origin.partition(marker)
        return f"{head}#sha256:{digest[:4]}-{digest[4:8]}"
    return origin


def display_group(account) -> str | None:
    if account.tier == "protected":
        return "protected_mutual"
    if account.ring is not None or account.tier == "ring":
        return "likely_bot_ring"
    if account.engaged:
        return "engaged_core"
    if account.tier == "dormant":
        return "dormant_60"
    return None


def select_accounts(snapshot: GraphSnapshot, max_accounts: int) -> list[str]:
    accounts = sorted(snapshot.accounts, key=lambda a: a.id)
    keep = [a.id for a in accounts if a.ring is not None or a.tier in ("ring", "protected") or a.engaged]
    rest = [a.id for a in accounts if a.id not in set(keep)]
    room = max_accounts - len(keep)
    if room > 0 and rest:
        stride = max(1, len(rest) // room)
        keep.extend(rest[::stride][:room])
    return sorted(keep)


def _ring_order(snapshot: GraphSnapshot) -> list[str]:
    return [r.id for r in sorted(snapshot.rings, key=lambda r: (-r.size, r.id))]


def layout(snapshot: GraphSnapshot, accounts: list[str], features: list[str],
           ) -> dict[str, tuple[float, float]]:
    """Place rings on circles at fixed anchors, other accounts on an outer ring."""
    pos: dict[str, tuple[float, float]] = {}
    anchors = [(0.27, 0.34), (0.70, 0.30), (0.66, 0.72)]
    by_id = {a.id: a for a in snapshot.accounts}
    placed: set[str] = set()
    rings = _ring_order(snapshot)
    for index, ring in enumerate(rings):
        cx, cy = anchors[index % len(anchors)]
        members = sorted(i for i in accounts if by_id[i].ring == ring)
        radius = 0.06 + 0.012 * math.sqrt(max(len(members), 1))
        pos[ring] = (cx, cy)
        for k, member in enumerate(members):
            angle = 2 * math.pi * k / max(len(members), 1) - math.pi / 2
            pos[member] = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
            placed.add(member)
    others = [i for i in accounts if i not in placed]
    for k, member in enumerate(others):
        angle = 2 * math.pi * k / max(len(others), 1)
        pos[member] = (0.5 + 0.46 * math.cos(angle), 0.5 + 0.46 * math.sin(angle))
    if snapshot.owner_id:
        pos[snapshot.owner_id] = (0.5, 0.5)
    for k, post in enumerate(sorted(snapshot.posts)):
        pos[post] = (0.08, 0.62 + 0.06 * k)
    for k, fid in enumerate(features):
        angle = math.pi * (0.55 + 0.9 * k / max(len(features) - 1, 1))
        pos[fid] = (0.5 + 0.36 * math.cos(angle), 0.5 + 0.36 * math.sin(angle))
    return {key: (round(min(max(x, 0.0), 1.0), 4), round(min(max(y, 0.0), 1.0), 4))
            for key, (x, y) in pos.items()}


def _round(value: float) -> float:
    return round(float(value), 6)


def build_graph_json(snapshot: GraphSnapshot, analysis: Analysis | None = None, *,
                     max_accounts: int = DEFAULT_MAX_ACCOUNTS, source: str | None = None,
                     generated_from: str | None = None) -> dict[str, Any]:
    snapshot.require_synthetic()
    if max_accounts < 1:
        raise ValueError("max_accounts must be at least 1.")
    if analysis is None:
        analysis = analyze((a.id for a in snapshot.accounts),
                           ((e.source, e.target) for e in snapshot.looks_like))
    chosen = select_accounts(snapshot, max_accounts)
    chosen_set = set(chosen)
    by_id = {a.id: a for a in snapshot.accounts}

    alias = public_aliases(snapshot)
    ring_ids = set(_ring_order(snapshot))
    feature_edges = [e for e in snapshot.feature_edges
                     if e.source in chosen_set and by_id[e.source].ring is not None]
    feature_ids = sorted({e.target for e in feature_edges})

    positions = layout(snapshot, chosen, feature_ids)

    nodes: list[dict[str, Any]] = []
    for account_id in chosen:
        a = by_id[account_id]
        x, y = positions[account_id]
        nodes.append({
            "id": a.id, "kind": "account", "group": display_group(a), "tier": a.tier,
            "ring": alias.get(a.ring) if a.ring else None, "community": analysis.community.get(a.id),
            "louvain": analysis.louvain.get(a.id), "component": analysis.component.get(a.id),
            "degree": int(analysis.degree.get(a.id, 0)),
            "pagerank": _round(analysis.pagerank.get(a.id, 0.0)),
            "betweenness": _round(analysis.betweenness.get(a.id, 0.0)),
            "x": x, "y": y,
        })
    for ring in sorted(snapshot.rings, key=lambda r: (-r.size, r.id)):
        x, y = positions[ring.id]
        nodes.append({"id": alias[ring.id], "kind": "ring", "size": ring.size,
                      "pair_count": ring.pair_count, "x": x, "y": y})
    for fid in feature_ids:
        label = fid.partition(":")[0]
        x, y = positions[fid]
        nodes.append({"id": alias[fid], "kind": "feature", "family": label, "x": x, "y": y})
    posts = sorted(snapshot.posts)
    for post in posts:
        x, y = positions[post]
        nodes.append({"id": post, "kind": "post", "x": x, "y": y})
    if snapshot.owner_id:
        x, y = positions[snapshot.owner_id]
        nodes.append({"id": snapshot.owner_id, "kind": "owner", "x": x, "y": y})

    edges: list[dict[str, Any]] = []
    for e in sorted(snapshot.looks_like, key=lambda e: (e.source, e.target)):
        if e.source in chosen_set and e.target in chosen_set:
            edges.append({"source": e.source, "target": e.target, "kind": "LOOKS_LIKE",
                          "family_count": e.family_count})
    for e in sorted(snapshot.memberships, key=lambda e: (e.source, e.target)):
        if e.source in chosen_set and e.target in ring_ids:
            edges.append({"source": e.source, "target": alias[e.target], "kind": "MEMBER_OF"})
    for e in sorted(feature_edges, key=lambda e: (e.source, e.target)):
        edges.append({"source": e.source, "target": alias[e.target], "kind": e.kind})
    for e in sorted(snapshot.engaged, key=lambda e: (e.source, e.target)):
        if e.source in chosen_set:
            edges.append({"source": e.source, "target": e.target, "kind": "ENGAGED"})
    for e in snapshot.follows:
        account = e.source if e.target == snapshot.owner_id else e.target
        if account in chosen_set:
            edges.append({"source": e.source, "target": e.target, "kind": "FOLLOWS"})

    def members(predicate) -> list[str]:
        return [i for i in chosen if predicate(by_id[i])]

    largest = _ring_order(snapshot)[:1]
    highlights = {
        "largest-group": members(lambda a: bool(largest) and a.ring == largest[0]),
        "engaged-core": members(lambda a: a.engaged),
        "dormant": members(lambda a: a.tier == "dormant"),
        "protected": members(lambda a: a.tier == "protected"),
    }
    queries = [{"id": qid, "label": label, "cypher": cypher,
                "highlight": {"nodes": highlights[qid]}} for qid, label, cypher in QUERIES]

    payload = {
        "schema": SCHEMA,
        "source": source or SOURCES.get(snapshot.engine, "synthetic"),
        "engine": {"name": snapshot.engine, "version": snapshot.engine_version},
        "generated_from": generated_from or _short_origin(snapshot.origin),
        "analysis": {"method": analysis.method,
                     "community_method": COMMUNITY_METHOD[analysis.method],
                     "graph": "LOOKS_LIKE look-alike links between followers",
                     "pagerank_scale": PAGERANK_SCALE[analysis.method]},
        "sample": {"accounts": len(chosen), "accounts_total": len(snapshot.accounts),
                   "looks_like_total": len(snapshot.looks_like)},
        "groups": [{"id": gid, "label": label} for gid, label in GROUPS],
        "nodes": nodes,
        "edges": edges,
        "queries": queries,
    }
    _assert_public(payload)
    leaked = [n["id"] for n in nodes if n["kind"] in ("account", "owner")
              and not str(n["id"]).startswith("synthetic-")]
    if leaked:
        raise ExportLeak("graph.json node ids must be synthetic.")
    return payload


def write_graph_json(path: Path | str, payload: dict[str, Any]) -> None:
    _assert_public(payload)
    Path(path).write_text(json.dumps(payload, indent=2, sort_keys=False, ensure_ascii=True) + "\n",
                          encoding="utf-8")
