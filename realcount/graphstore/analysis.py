"""Deterministic pure-Python graph analytics on the undirected LOOKS_LIKE graph.

Used for the offline export, and as the reference the Neo4j GDS results are compared with.
The graph is the look-alike graph: nodes are accounts and edges join followers that share
features. It is not a follower-to-follower follow graph.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Iterable, Mapping

Adjacency = dict[str, set[str]]


@dataclass(frozen=True)
class Analysis:
    method: str
    component: dict[str, int]
    community: dict[str, int]
    louvain: dict[str, int]
    degree: dict[str, int]
    pagerank: dict[str, float]
    betweenness: dict[str, float]


def adjacency(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> Adjacency:
    adj: Adjacency = {n: set() for n in nodes}
    for a, b in edges:
        if a == b:
            continue
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    return adj


def renumber(labels: Mapping[str, int]) -> dict[str, int]:
    """Renumber group ids 0..k-1 by descending size, then by smallest member id."""
    members: dict[int, list[str]] = defaultdict(list)
    for node, label in labels.items():
        members[label].append(node)
    order = sorted(members, key=lambda label: (-len(members[label]), min(members[label])))
    mapping = {label: index for index, label in enumerate(order)}
    return {node: mapping[label] for node, label in labels.items()}


def components(adj: Adjacency) -> dict[str, int]:
    labels: dict[str, int] = {}
    current = 0
    for start in sorted(adj):
        if start in labels:
            continue
        labels[start] = current
        queue = deque([start])
        while queue:
            node = queue.popleft()
            for peer in sorted(adj[node]):
                if peer not in labels:
                    labels[peer] = current
                    queue.append(peer)
        current += 1
    return renumber(labels)


def label_propagation(adj: Adjacency, max_iterations: int = 50) -> dict[str, int]:
    labels = {node: index for index, node in enumerate(sorted(adj))}
    for _ in range(max_iterations):
        changed = False
        for node in sorted(adj):
            if not adj[node]:
                continue
            counts: dict[int, int] = defaultdict(int)
            for peer in adj[node]:
                counts[labels[peer]] += 1
            best = min(counts, key=lambda label: (-counts[label], label))
            if best != labels[node]:
                labels[node] = best
                changed = True
        if not changed:
            break
    return renumber(labels)


def louvain(adj: Adjacency, max_passes: int = 20) -> dict[str, int]:
    """One-level Louvain local moving in a fixed node order, deterministic."""
    nodes = sorted(adj)
    degree = {n: len(adj[n]) for n in nodes}
    m2 = sum(degree.values())
    community = {n: n for n in nodes}
    total = {n: degree[n] for n in nodes}
    if m2 == 0:
        return renumber({n: i for i, n in enumerate(nodes)})
    for _ in range(max_passes):
        moved = False
        for node in nodes:
            own = community[node]
            links: dict[str, int] = defaultdict(int)
            for peer in adj[node]:
                links[community[peer]] += 1
            total[own] -= degree[node]
            best, best_gain = own, links.get(own, 0) - total[own] * degree[node] / m2
            for candidate in sorted(links):
                gain = links[candidate] - total[candidate] * degree[node] / m2
                if gain > best_gain + 1e-12:
                    best, best_gain = candidate, gain
            total[best] += degree[node]
            if best != own:
                community[node] = best
                moved = True
        if not moved:
            break
    ids = {c: i for i, c in enumerate(sorted(set(community.values())))}
    return renumber({n: ids[c] for n, c in community.items()})


def pagerank(adj: Adjacency, damping: float = 0.85, iterations: int = 100,
             tolerance: float = 1e-10) -> dict[str, float]:
    nodes = sorted(adj)
    n = len(nodes)
    if n == 0:
        return {}
    rank = {node: 1.0 / n for node in nodes}
    for _ in range(iterations):
        dangling = sum(rank[node] for node in nodes if not adj[node])
        nxt = {node: (1.0 - damping) / n + damping * dangling / n for node in nodes}
        for node in nodes:
            if adj[node]:
                share = damping * rank[node] / len(adj[node])
                for peer in adj[node]:
                    nxt[peer] += share
        delta = sum(abs(nxt[node] - rank[node]) for node in nodes)
        rank = nxt
        if delta < tolerance:
            break
    return rank


def betweenness(adj: Adjacency) -> dict[str, float]:
    """Brandes betweenness for undirected, unweighted graphs, normalized like GDS is not:
    raw pair counts, matching gds.betweenness defaults (undirected counts each pair once)."""
    score = {node: 0.0 for node in adj}
    for source in sorted(adj):
        stack: list[str] = []
        preds: dict[str, list[str]] = {node: [] for node in adj}
        sigma = dict.fromkeys(adj, 0.0)
        dist = dict.fromkeys(adj, -1)
        sigma[source], dist[source] = 1.0, 0
        queue = deque([source])
        while queue:
            v = queue.popleft()
            stack.append(v)
            for w in sorted(adj[v]):
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    preds[w].append(v)
        delta = dict.fromkeys(adj, 0.0)
        while stack:
            w = stack.pop()
            for v in preds[w]:
                delta[v] += sigma[v] / sigma[w] * (1.0 + delta[w])
            if w != source:
                score[w] += delta[w]
    return {node: value / 2.0 for node, value in score.items()}


def analyze(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> Analysis:
    adj = adjacency(nodes, edges)
    return Analysis(
        method="python-offline",
        component=components(adj),
        community=label_propagation(adj),
        louvain=louvain(adj),
        degree={n: len(adj[n]) for n in adj},
        pagerank=pagerank(adj),
        betweenness=betweenness(adj),
    )
