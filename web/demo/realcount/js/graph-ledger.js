// Variation A Paper Census Graph Ledger: pure graph selectors + SVG renderer.
// Reads realcount.graph.v1 (web/demo/realcount/data/graph.json) with zero dependencies.
import { fmt } from "./format.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const VB_W = 880;
const VB_H = 420;
const PAD_X = 56;
const PAD_Y = 36;

export function projectPoint(x, y) {
  return {
    px: Math.round((PAD_X + (Number(x) || 0) * (VB_W - PAD_X * 2)) * 10) / 10,
    py: Math.round((PAD_Y + (Number(y) || 0) * (VB_H - PAD_Y * 2)) * 10) / 10,
  };
}

export function graphSummary(graph) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const tiers = {};
  const groups = {};
  const rings = [];
  for (const n of nodes) {
    if (n.kind === "account") {
      tiers[n.tier || "unknown"] = (tiers[n.tier || "unknown"] || 0) + 1;
      if (n.group) groups[n.group] = (groups[n.group] || 0) + 1;
    } else if (n.kind === "ring") {
      rings.push({ id: n.id, size: n.size || 0, pairCount: n.pair_count || 0 });
    }
  }
  rings.sort((a, b) => b.size - a.size || a.id.localeCompare(b.id));
  const engine = graph?.engine?.name
    ? `${graph.engine.name}${graph.engine.version ? " " + graph.engine.version : ""}`
    : "GraphStore";
  return {
    schema: graph?.schema || "unknown",
    engine,
    source: graph?.source || "synthetic",
    analysisMethod: graph?.analysis?.method || "offline",
    accountsSampled: graph?.sample?.accounts ?? nodes.filter((n) => n.kind === "account").length,
    accountsTotal: graph?.sample?.accounts_total ?? 0,
    looksLikeTotal: graph?.sample?.looks_like_total ?? edges.filter((e) => e.kind === "LOOKS_LIKE").length,
    nodeCount: nodes.length,
    edgeCount: edges.length,
    tiers,
    groups,
    rings,
  };
}

export function ringHulls(graph) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const rings = nodes.filter((n) => n.kind === "ring");
  return rings.map((r) => {
    const members = nodes.filter((n) => n.kind === "account" && n.ring === r.id);
    const center = projectPoint(r.x, r.y);
    let maxDx = 34;
    let maxDy = 26;
    for (const m of members) {
      const pt = projectPoint(m.x, m.y);
      maxDx = Math.max(maxDx, Math.abs(pt.px - center.px) + 16);
      maxDy = Math.max(maxDy, Math.abs(pt.py - center.py) + 14);
    }
    return {
      id: r.id,
      cx: center.px,
      cy: center.py,
      rx: Math.round(maxDx),
      ry: Math.round(maxDy),
      size: r.size || members.length,
      pairCount: r.pair_count || 0,
      label: `Ring ${r.size || members.length} (${fmt(r.pair_count || 0)} pairs)`,
    };
  }).sort((a, b) => b.size - a.size || a.id.localeCompare(b.id));
}

export function filterByLens(graph, lensId) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const queries = Array.isArray(graph?.queries) ? graph.queries : [];
  const summary = graphSummary(graph);

  if (!lensId || lensId === "all") {
    const allIds = new Set(nodes.map((n) => n.id));
    const allEdges = new Set(edges.map((_, i) => i));
    const defaultCypher = queries[0]?.cypher || "MATCH (a:Account)-[r]->(b) RETURN a, r, b LIMIT 25";
    return {
      lensId: "all",
      label: "All clusters",
      cypher: defaultCypher,
      highlightedNodes: allIds,
      highlightedEdges: allEdges,
      evidence: {
        title: `Overview: ${fmt(summary.accountsTotal)} synthetic followers (${fmt(summary.accountsSampled)} plotted)`,
        rows: [
          { k: "engine", v: `${summary.engine} (${summary.analysisMethod})` },
          { k: "looks_like_edges", v: `${fmt(summary.looksLikeTotal)} shared-feature links` },
          { k: "rings", v: summary.rings.map((r) => `${r.size} members`).join(" / ") || "none" },
          { k: "protected", v: `${fmt(summary.tiers.protected || 0)} guarded accounts` },
        ],
      },
    };
  }

  const query = queries.find((q) => q.id === lensId);
  if (!query) return filterByLens(graph, "all");

  const primary = new Set(query.highlight?.nodes || []);
  const highlightedNodes = new Set(primary);
  const highlightedEdges = new Set();

  edges.forEach((e, idx) => {
    const sIn = primary.has(e.source);
    const tIn = primary.has(e.target);
    if (sIn && tIn) {
      highlightedEdges.add(idx);
    } else if ((sIn || tIn) && e.kind !== "FOLLOWS") {
      highlightedEdges.add(idx);
      highlightedNodes.add(e.source);
      highlightedNodes.add(e.target);
    }
  });

  const matchingAccounts = nodes.filter((n) => n.kind === "account" && primary.has(n.id));
  const avgDeg = matchingAccounts.length
    ? (matchingAccounts.reduce((acc, n) => acc + (n.degree || 0), 0) / matchingAccounts.length).toFixed(1)
    : "0.0";
  const ringsTouched = [...new Set(matchingAccounts.map((n) => n.ring).filter(Boolean))];

  return {
    lensId: query.id,
    label: query.label || query.id,
    cypher: query.cypher || "",
    highlightedNodes,
    highlightedEdges,
    evidence: {
      title: `Lens: ${query.label || query.id}`,
      rows: [
        { k: "matched_accounts", v: fmt(matchingAccounts.length) },
        { k: "connected_edges", v: fmt(highlightedEdges.size) },
        { k: "avg_looks_like_degree", v: avgDeg },
        { k: "rings_touched", v: ringsTouched.length ? ringsTouched.join(", ") : "none" },
      ],
    },
  };
}

export function nodeEvidence(graph, nodeId) {
  const nodes = Array.isArray(graph?.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph?.edges) ? graph.edges : [];
  const node = nodes.find((n) => n.id === nodeId);
  if (!node) return null;
  const incident = edges.filter((e) => e.source === nodeId || e.target === nodeId);
  const edgeKinds = {};
  for (const e of incident) edgeKinds[e.kind] = (edgeKinds[e.kind] || 0) + 1;
  const edgeSummary = Object.entries(edgeKinds)
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${k}: ${v}`)
    .join(", ") || "none";

  const rows = [
    { k: "kind", v: node.kind },
  ];
  if (node.kind === "account") {
    rows.push({ k: "tier / group", v: `${node.tier || "none"} / ${node.group || "unassigned"}` });
    rows.push({ k: "community / degree", v: `#${node.community ?? "-"} / deg ${node.degree ?? 0}` });
    rows.push({ k: "pagerank", v: Number(node.pagerank || 0).toFixed(6) });
    if (node.ring) rows.push({ k: "ring", v: node.ring });
  } else if (node.kind === "ring") {
    rows.push({ k: "members", v: fmt(node.size || 0) });
    rows.push({ k: "qualifying_pairs", v: fmt(node.pair_count || 0) });
  } else if (node.kind === "feature") {
    rows.push({ k: "family", v: node.family || "shared" });
  }
  rows.push({ k: "edges", v: edgeSummary });

  return {
    title: `Selected: ${node.id}`,
    rows,
  };
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

function nodeClass(n) {
  if (n.kind === "owner") return "g-node n-owner";
  if (n.kind === "ring") return "g-node n-ring-hub";
  if (n.kind === "post") return "g-node n-post";
  if (n.kind === "feature") return "g-node n-feature";
  if (n.tier === "ring" || n.group === "likely_bot_ring") return "g-node n-ring";
  if (n.tier === "protected" || n.group === "protected_mutual") return "g-node n-shield";
  if (n.tier === "dormant" || n.group === "dormant_60") return "g-node n-dormant";
  return "g-node n-healthy";
}

function edgeClass(e) {
  if (e.kind === "LOOKS_LIKE" || e.kind === "MEMBER_OF") return "g-edge e-ring";
  if (e.kind === "ENGAGED") return "g-edge e-engaged";
  return "g-edge";
}

function renderEvidence(cardEl, evidence) {
  if (!cardEl || !evidence) return;
  cardEl.replaceChildren();
  const h3 = document.createElement("h3");
  h3.textContent = evidence.title;
  cardEl.append(h3);
  for (const row of evidence.rows) {
    const div = document.createElement("div");
    div.className = "evidence-kv";
    div.textContent = `${row.k}: ${row.v}`;
    cardEl.append(div);
  }
}

export function renderGraphLedger(root, graph) {
  const badge = root.querySelector("#graph-badge");
  const lensBar = root.querySelector("#graph-lens-bar");
  const svg = root.querySelector("#graph-svg");
  const cypherEl = root.querySelector("#cypher-code");
  const evidenceEl = root.querySelector("#evidence-card");
  if (!svg || !lensBar) return;

  const summary = graphSummary(graph);
  if (badge) {
    badge.textContent = `Synthetic demo · ${fmt(summary.accountsTotal)} accounts · ${fmt(summary.looksLikeTotal)} :LOOKS_LIKE edges · ${summary.engine}`;
  }

  // Build lens buttons
  const lenses = [{ id: "all", label: `All clusters (${fmt(summary.accountsTotal)})` }];
  for (const q of graph.queries || []) lenses.push({ id: q.id, label: q.label || q.id });

  lensBar.replaceChildren(...lenses.map((l, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "lens-btn";
    btn.dataset.lens = l.id;
    btn.setAttribute("aria-pressed", idx === 0 ? "true" : "false");
    btn.textContent = l.label;
    return btn;
  }));

  // Map positions
  const coords = new Map();
  for (const n of graph.nodes || []) coords.set(n.id, projectPoint(n.x, n.y));

  // Build SVG layers
  svg.replaceChildren();
  const defs = svgEl("defs");
  const pat = svgEl("pattern", { id: "paperDots", width: 22, height: 22, patternUnits: "userSpaceOnUse" });
  pat.append(svgEl("circle", { cx: 2, cy: 2, r: 1, class: "g-dot" }));
  defs.append(pat);
  svg.append(defs);
  svg.append(svgEl("rect", { width: VB_W, height: VB_H, fill: "url(#paperDots)" }));

  const hullLayer = svgEl("g", { class: "g-hulls" });
  for (const h of ringHulls(graph)) {
    hullLayer.append(svgEl("ellipse", { cx: h.cx, cy: h.cy, rx: h.rx, ry: h.ry, class: "g-hull" }));
    const txt = svgEl("text", { x: h.cx, y: Math.max(18, h.cy - h.ry - 6), "text-anchor": "middle", class: "g-ring-lbl" });
    txt.textContent = h.label;
    hullLayer.append(txt);
  }
  svg.append(hullLayer);

  // Render sampled edges (prioritize LOOKS_LIKE, MEMBER_OF, ENGAGED; cap FOLLOWS so canvas stays crisp)
  const edgeLayer = svgEl("g", { class: "g-edges" });
  const edgeEls = [];
  let followsDrawn = 0;
  (graph.edges || []).forEach((e, idx) => {
    if (e.kind === "FOLLOWS") {
      followsDrawn += 1;
      if (followsDrawn > 90) return;
    }
    const s = coords.get(e.source);
    const t = coords.get(e.target);
    if (!s || !t) return;
    const line = svgEl("line", {
      x1: s.px, y1: s.py, x2: t.px, y2: t.py,
      class: edgeClass(e),
      "data-edge-idx": idx,
    });
    edgeLayer.append(line);
    edgeEls.push({ idx, el: line });
  });
  svg.append(edgeLayer);

  // Render nodes
  const nodeLayer = svgEl("g", { class: "g-nodes" });
  const nodeEls = new Map();
  for (const n of graph.nodes || []) {
    const pt = coords.get(n.id);
    if (!pt) continue;
    let el;
    if (n.kind === "feature") {
      el = svgEl("rect", { x: pt.px - 4, y: pt.py - 4, width: 8, height: 8, rx: 1.5, class: nodeClass(n) });
    } else if (n.kind === "post") {
      el = svgEl("rect", { x: pt.px - 5, y: pt.py - 5, width: 10, height: 10, rx: 2, class: nodeClass(n) });
    } else {
      const r = n.kind === "owner" ? 13 : n.kind === "ring" ? 7 : n.tier === "ring" ? 4.2 : 3.5;
      el = svgEl("circle", { cx: pt.px, cy: pt.py, r, class: nodeClass(n) });
    }
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "button");
    el.setAttribute("aria-label", `${n.kind} ${n.id}${n.tier ? ", tier " + n.tier : ""}`);
    el.dataset.nodeId = n.id;
    const title = svgEl("title");
    title.textContent = `${n.id} (${n.tier || n.kind})`;
    el.append(title);
    nodeLayer.append(el);
    nodeEls.set(n.id, el);
  }
  svg.append(nodeLayer);

  // Label owner node
  const owner = (graph.nodes || []).find((n) => n.kind === "owner");
  if (owner) {
    const pt = coords.get(owner.id);
    if (pt) {
      const lbl = svgEl("text", { x: pt.px, y: pt.py + 3.5, "text-anchor": "middle", class: "g-label-inv" });
      lbl.textContent = "Me";
      svg.append(lbl);
    }
  }

  let selectedNodeId = null;

  function selectNode(nodeId) {
    if (selectedNodeId && nodeEls.has(selectedNodeId)) {
      nodeEls.get(selectedNodeId).classList.remove("is-selected");
    }
    selectedNodeId = nodeId;
    if (nodeId && nodeEls.has(nodeId)) {
      nodeEls.get(nodeId).classList.add("is-selected");
      renderEvidence(evidenceEl, nodeEvidence(graph, nodeId));
    }
  }

  nodeLayer.addEventListener("click", (e) => {
    const target = e.target.closest("[data-node-id]");
    if (target) selectNode(target.dataset.nodeId);
  });
  nodeLayer.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const target = e.target.closest("[data-node-id]");
    if (target) {
      e.preventDefault();
      selectNode(target.dataset.nodeId);
    }
  });

  function applyLens(lensId) {
    const res = filterByLens(graph, lensId);
    lensBar.querySelectorAll(".lens-btn").forEach((b) => {
      b.setAttribute("aria-pressed", String(b.dataset.lens === res.lensId));
    });
    const isAll = res.lensId === "all";
    for (const [id, el] of nodeEls.entries()) {
      el.classList.toggle("is-dim", !isAll && !res.highlightedNodes.has(id));
    }
    for (const { idx, el } of edgeEls) {
      el.classList.toggle("is-dim", !isAll && !res.highlightedEdges.has(idx));
    }
    if (cypherEl) cypherEl.textContent = res.cypher;
    if (selectedNodeId && nodeEls.has(selectedNodeId)) {
      nodeEls.get(selectedNodeId).classList.remove("is-selected");
      selectedNodeId = null;
    }
    renderEvidence(evidenceEl, res.evidence);
  }

  lensBar.addEventListener("click", (e) => {
    const btn = e.target.closest(".lens-btn");
    if (btn) applyLens(btn.dataset.lens);
  });

  applyLens("all");
}
