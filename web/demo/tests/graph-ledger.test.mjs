import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { graphSummary, filterByLens, nodeEvidence, ringHulls, projectPoint } from "../realcount/js/graph-ledger.js";
import { unmaskedHandles } from "../realcount/js/mask.js";

const text = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const graph = JSON.parse(text("../realcount/data/graph.json"));

test("graph.json follows realcount.graph.v1 and has zero unmasked handles", () => {
  assert.equal(graph.schema, "realcount.graph.v1");
  assert.ok(Array.isArray(graph.nodes) && graph.nodes.length > 0);
  assert.ok(Array.isArray(graph.edges) && graph.edges.length > 0);
  assert.ok(Array.isArray(graph.queries) && graph.queries.length >= 4);
  assert.deepEqual(unmaskedHandles(text("../realcount/data/graph.json"), "gabe_onchain"), []);
  const accountIds = graph.nodes.filter((n) => n.kind === "account").map((n) => n.id);
  assert.ok(accountIds.every((id) => id.startsWith("synthetic-")));
});

test("graphSummary aggregates counts, rings and engine metadata", () => {
  const s = graphSummary(graph);
  assert.equal(s.schema, "realcount.graph.v1");
  assert.equal(s.accountsTotal, 2000);
  assert.equal(s.looksLikeTotal, 1185);
  assert.deepEqual(s.rings.map((r) => r.size), [40, 25, 15]);
  assert.ok(s.engine.length > 0);
});

test("ringHulls produces three ordered hulls within SVG bounds", () => {
  const hulls = ringHulls(graph);
  assert.deepEqual(hulls.map((h) => h.size), [40, 25, 15]);
  for (const h of hulls) {
    assert.ok(h.cx > 0 && h.cx < 880);
    assert.ok(h.cy > 0 && h.cy < 420);
    assert.ok(h.rx >= 34 && h.ry >= 26);
  }
});

test("filterByLens highlights matching accounts and returns parameterized Cypher", () => {
  const all = filterByLens(graph, "all");
  assert.equal(all.lensId, "all");
  assert.equal(all.highlightedNodes.size, graph.nodes.length);

  const ringLens = filterByLens(graph, "largest-group");
  assert.equal(ringLens.lensId, "largest-group");
  assert.ok(ringLens.cypher.includes("MEMBER_OF"));
  assert.ok(ringLens.highlightedNodes.size >= 40);
  assert.ok(ringLens.highlightedEdges.size > 0);

  const unknown = filterByLens(graph, "does-not-exist");
  assert.equal(unknown.lensId, "all");
});

test("nodeEvidence inspects accounts, rings and features", () => {
  const account = graph.nodes.find((n) => n.kind === "account" && n.ring);
  const ev = nodeEvidence(graph, account.id);
  assert.ok(ev.title.includes(account.id));
  assert.ok(ev.rows.some((r) => r.k === "ring" && r.v === account.ring));

  const ring = graph.nodes.find((n) => n.kind === "ring");
  const rev = nodeEvidence(graph, ring.id);
  assert.ok(rev.rows.some((r) => r.k === "members"));

  assert.equal(nodeEvidence(graph, "missing-node"), null);
});

test("projectPoint maps normalized coordinates inside 880x420 viewBox", () => {
  const tl = projectPoint(0, 0);
  const br = projectPoint(1, 1);
  assert.ok(tl.px >= 0 && tl.py >= 0);
  assert.ok(br.px <= 880 && br.py <= 420);
});

test("graph.json loads independently in main.js so Followers demo never blanks", () => {
  const src = text("../realcount/js/main.js");
  const mainLoad = src.match(/const \[snapshot, run, rules[^\]]*\] = await Promise\.all\(\[[^\]]*\]\)/)[0];
  assert.ok(!mainLoad.includes("graph.json"), mainLoad);
  assert.match(src, /load\("graph\.json"\)\.catch\(/);
});

test("every named import in main.js exists on its target ES module", async () => {
  const src = text("../realcount/js/main.js");
  for (const [, names, mod] of src.matchAll(/^import\s+\{([^}]+)\}\s+from\s+"(\.\/[^"]+)";/gm)) {
    const target = await import(new URL("../realcount/js/" + mod.slice(2), import.meta.url));
    for (const raw of names.split(",")) {
      const sym = raw.trim().split(/\s+as\s+/)[0].trim();
      assert.ok(sym in target, `${mod} missing export ${sym}`);
    }
  }
});

test("a slow graph.json never delays the Following lane, upload wiring or the ready state", () => {
  const src = text("../realcount/js/main.js");
  assert.ok(!/await\s+(graphPromise|Promise\.all\(\[[^\]]*graphPromise)/.test(src), "graph.json is awaited on the readiness path");
  const ready = src.indexOf('document.body.dataset.state = "ready"');
  const graphRender = src.indexOf("graphPromise.then(");
  assert.ok(ready > 0 && graphRender > ready, "graph ledger should render after the dashboard is ready");
  assert.ok(src.indexOf("wireUpload(rules, snapshot)") < ready);
});

test("sections hidden by script stay collapsed even when a class sets display", () => {
  const css = (text("../realcount/css/app.css") + "\n" + text("../realcount/css/tokens.css")).replace(/\/\*[\s\S]*?\*\//g, "");
  const html = text("../realcount/index.html");
  const main = text("../realcount/js/main.js");
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, sel, body]) => ({
    selectors: sel.split(",").map((x) => x.trim()),
    display: (body.match(/(?:^|;)\s*display\s*:\s*([^;!]+)/) || [])[1]?.trim(),
  }));
  const byId = (id) => {
    const el = html.match(new RegExp("<(\\w+)[^>]*\\sid=\"" + id + "\"[^>]*>"));
    assert.ok(el, "missing element #" + id);
    return el[0];
  };
  const targets = new Set([...html.matchAll(/<(\w+)([^>]*\shidden(?=[\s>=])[^>]*)>/g)].map(([tag]) => tag));
  for (const [, id] of main.matchAll(/\$\("#([\w-]+)"\)\.hidden\s*=/g)) targets.add(byId(id));
  if (/\bsection\.hidden\s*=/.test(main)) targets.add(byId("following"));
  if (/\bgraphSection\.hidden\s*=/.test(main)) targets.add(byId("graph-ledger"));
  assert.ok([...targets].some((tag) => tag.includes('id="graph-ledger"')), "graph panel covered");
  for (const tag of targets) {
    const classes = ((tag.match(/\sclass="([^"]*)"/) || [])[1] || "").split(/\s+/).filter(Boolean);
    const setsDisplay = rules.some((r) => r.display && r.display !== "none"
      && r.selectors.some((sel) => !sel.includes("[hidden]") && classes.some((c) => new RegExp("\\." + c + "(?![\\w-])").test(sel))));
    if (!setsDisplay) continue;
    const collapsed = rules.some((r) => r.display === "none"
      && r.selectors.some((sel) => sel.includes("[hidden]") && classes.some((c) => sel.includes("." + c))));
    assert.ok(collapsed, tag + " sets display but has no [hidden] rule with display: none");
  }
});
