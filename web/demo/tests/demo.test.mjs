import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { classes, flaggedFor, ledger, progress } from "../realcount/js/selectors.js";
import { maskHandle, unmaskedHandles } from "../realcount/js/mask.js";
import { layout, ORDER } from "../realcount/js/unit-chart.js";
import { parseCsv, toSnapshot } from "../realcount/js/upload.js";
import { scoreRows, summarize } from "../realcount/js/audit.js";
import { followingBuckets, followingCandidateCount } from "../realcount/js/following.js";

const text = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const snapshot = JSON.parse(text("../realcount/data/snapshot.json"));
const run = JSON.parse(text("../realcount/data/run.json"));
const rules = JSON.parse(text("../realcount/data/rules.json"));
const followingSnapshot = JSON.parse(text("../realcount/data/following-snapshot.json"));
const followingRun = JSON.parse(text("../realcount/data/following-run.json"));

test("classes sum to the total and match the published counts", () => {
  const c = classes(snapshot);
  assert.equal(c.notFlagged + c.inactiveOnly + c.bot, snapshot.total_audited);
  assert.deepEqual(c, { notFlagged: 2216, inactiveOnly: 2426, bot: 593 });
});

test("flag rules count an account once", () => {
  assert.equal(flaggedFor(snapshot, { inactive: true, bot: true }), 3019); // 3,011 + 593 - 585
  assert.equal(flaggedFor(snapshot, { inactive: false, bot: true }), 593);
  assert.equal(flaggedFor(snapshot, { inactive: true, bot: false }), 3011);
});

test("ledger: 454 flagged, kept = 3,019 flagged - 2,565 approved", () => {
  const l = ledger(snapshot);
  assert.equal(l.flagged - l.approved, 454);
  assert.equal(l.kept, 454);
  assert.equal(l.total - l.flagged, l.notFlagged);
});

test("progress clamps and reports remaining", () => {
  assert.deepEqual(progress({ list_size: 10, done: 4 }), { done: 4, size: 10, remaining: 6, ratio: 0.4 });
  assert.equal(progress({ list_size: 0, done: 0 }).ratio, 0);
});

test("maskHandle keeps only the first and last character", () => {
  assert.equal(maskHandle("@river123"), "@r\u2022\u2022\u2022\u2022\u20223");
  assert.equal(maskHandle("a"), "@\u2022\u2022\u2022\u2022\u2022");
});

test("no unmasked handle other than the owner in the page or the data", () => {
  for (const file of ["../realcount/index.html", "../realcount/data/snapshot.json", "../realcount/data/run.json", "../realcount/data/following-snapshot.json", "../realcount/data/following-run.json"]) {
    assert.deepEqual(unmaskedHandles(text(file), "gabe_onchain"), [], file);
  }
});

test("app shell is noindex and every asset sits under /realcount/", () => {
  const html = text("../realcount/index.html");
  assert.match(html, /<meta name="robots" content="noindex, nofollow">/);
  for (const [, url] of html.matchAll(/(?:href|src)="(\/[^"]*)"/g)) assert.ok(url.startsWith("/realcount/"), url);
});

test("layout places one cell per follower, class by class", () => {
  const cells = layout({ notFlagged: 3, inactiveOnly: 2, bot: 1 }, 4);
  assert.equal(cells.length, 6);
  assert.deepEqual(cells.map((c) => c.key), ["notFlagged", "notFlagged", "notFlagged", "inactiveOnly", "inactiveOnly", "bot"]);
  assert.deepEqual([cells[4].col, cells[4].row], [0, 1]);
  assert.deepEqual(ORDER, ["notFlagged", "inactiveOnly", "bot"]);
});

test("csv parser handles quotes, commas and CRLF", () => {
  assert.deepEqual(parseCsv('username,bio\r\nann,"a, ""b"""\r\n'), [{ username: "ann", bio: 'a, "b"' }]);
});

test("a missing bio column is not scored as an empty bio", () => {
  const s = toSnapshot("username,posts\nbob,10\n", "f.csv", new Date("2026-12-17T00:00:00Z"));
  const [row] = scoreRows(s, rules);
  assert.ok(!row.flags.includes("empty_bio"));
});

test("the sample CSV scores end to end", () => {
  const s = toSnapshot(text("../realcount/data/sample-followers.csv"), "sample.csv", new Date("2026-12-17T14:00:00Z"));
  const sum = summarize(scoreRows(s, rules), s.fetched_at);
  assert.equal(sum.total_audited, 240);
  assert.equal(sum.flagged + sum.not_flagged, 240);
});

test("sample run is synthetic, masked and in step with its list", () => {
  assert.equal(run.recent.length <= 12, true);
  assert.ok(run.recent.every((s) => /^@.\u2022{5}.$/.test(s.handle_masked)));
});

test("stopped message follows the run state", async () => {
  const { stoppedDetail } = await import("../realcount/js/selectors.js");
  assert.equal(stoppedDetail({ blocked_not_unblocked: 0, recent: [] }), "Every account on the list is finished.");
  assert.equal(stoppedDetail({ blocked_not_unblocked: 1, recent: [] }), "1 account did not finish cleanly and needs a manual check.");
  assert.equal(stoppedDetail({ blocked_not_unblocked: 3, recent: [{ result: "check_needed" }] }), "3 accounts did not finish cleanly and need a manual check.");
  assert.equal(stoppedDetail({ recent: [{ result: "check_needed" }] }), "Some accounts need a manual check before resuming.");
});

test("demo Tech Stack names every README Tech Stack item", () => {
  const readme = text("../../../README.md");
  const section = readme.split("## Tech Stack")[1].split("## License")[0];
  const html = text("../realcount/index.html");
  const stack = html.split('aria-labelledby="h-stack"')[1].split("</section>")[0];
  const names = ["Python 3.11+", "Typer", "Neo4j", "Relate", "Cypher", "Relate MCP", "Codex", "SQLite", "Streamlit",
    "X API v2", "http.client", "HTML", "CSS", "JavaScript ES modules", "Canvas", "pytest", "Node.js test runner",
    "GitHub Actions", "gitleaks", "Vercel"];
  assert.equal(section.split("\n").filter((l) => l.startsWith("- ")).length, 12);
  for (const n of names) {
    assert.ok(section.includes(n), "README: " + n);
    assert.ok(stack.includes(n), "demo: " + n);
  }
});

test("following >30d snapshot buckets sum to total and guardrail toggles match", () => {
  const buckets = followingBuckets(followingSnapshot);
  const sum = buckets.reduce((acc, b) => acc + b.value, 0);
  assert.equal(sum, followingSnapshot.total_following);
  assert.equal(followingSnapshot.active + followingSnapshot.confirmed_inactive + followingSnapshot.unresolved_post, followingSnapshot.total_following);
  assert.equal(followingCandidateCount(followingSnapshot, { protectMutuals: true, protectVerified: false, protectProtected: false }), 142);
  assert.equal(followingCandidateCount(followingSnapshot, { protectMutuals: false, protectVerified: false, protectProtected: false }), 406);
  assert.equal(followingCandidateCount(followingSnapshot, { protectMutuals: true, protectVerified: true, protectProtected: false }), 72);
  assert.equal(followingCandidateCount(followingSnapshot, { protectMutuals: true, protectVerified: true, protectProtected: true }), 70);
});

// Minimal DOM stand-in so views.js:barList() can render under node --test.
function fakeDocument() {
  const make = (tag) => {
    const node = {
      tag, className: "", textContent: "", style: {}, children: [],
      set innerHTML(html) {
        node.children = [...html.matchAll(/<(\w+)(?: class="([^"]*)")?>/g)].map(([, t, cls]) => {
          const child = make(t);
          child.className = cls || "";
          return child;
        });
      },
      querySelector(sel) {
        const all = [];
        const walk = (n) => n.children.forEach((c) => { all.push(c); walk(c); });
        walk(node);
        if (sel === "i") return all.find((c) => c.tag === "i");
        return all.find((c) => c.className.split(" ").includes(sel.slice(1)));
      },
      replaceChildren(...nodes) { node.children = nodes; },
    };
    return node;
  };
  return { createElement: make };
}

test("B4: Following bars render through barList with real values, widths and tones", async () => {
  const { barList } = await import("../realcount/js/views.js");
  const hadDocument = "document" in globalThis;
  globalThis.document = fakeDocument();
  try {
    const el = document.createElement("div");
    const rows = followingBuckets(followingSnapshot);
    barList(el, rows);
    assert.equal(el.children.length, rows.length);
    const widths = el.children.map((bar) => bar.querySelector("i").style.width);
    assert.ok(widths.every((w) => /^\d+\.\d{2}%$/.test(w)), widths.join(","));
    assert.equal(widths[0], "100.00%"); // lt30 = 1,966 is the largest bucket
    const tones = el.children.map((bar) => bar.querySelector("i").className);
    assert.ok(tones.every((t) => ["tone-real", "tone-inactive", "tone-bot"].includes(t)), tones.join(","));
    const values = el.children.map((bar) => bar.querySelector(".bar-value").textContent);
    assert.deepEqual(values, ["1,966", "127", "72", "78", "128", "1", "7"]);
  } finally {
    if (!hadDocument) delete globalThis.document;
  }
});

test("S4: every one of the 8 guardrail toggle combinations shows its own exported count", () => {
  const expected = {
    "000": 406, "001": 398, "010": 280, "011": 274, "100": 142, "101": 138, "110": 72, "111": 70,
  };
  for (const [bits, n] of Object.entries(expected)) {
    const guards = { protectMutuals: bits[0] === "1", protectVerified: bits[1] === "1", protectProtected: bits[2] === "1" };
    assert.equal(followingCandidateCount(followingSnapshot, guards), n, bits);
  }
  // Round 1 snapshots that only carry the legacy aliases still resolve the four original states.
  const legacy = { confirmed_inactive: 406, guardrail_scenarios: {
    protect_mutuals: 142, unfollow_all: 406, protect_mutuals_and_verified: 72, protect_mutuals_verified_and_protected: 70 } };
  assert.equal(followingCandidateCount(legacy, { protectMutuals: true, protectVerified: false, protectProtected: false }), 142);
  assert.equal(followingCandidateCount(legacy, { protectMutuals: false, protectVerified: false, protectProtected: false }), 406);
});

test("S5: the Followers demo does not depend on the Following JSON files loading", () => {
  const src = text("../realcount/js/main.js");
  const mainLoad = src.match(/const \[snapshot, run, rules[^\]]*\] = await Promise\.all\(\[[^\]]*\]\)/)[0];
  assert.ok(!mainLoad.includes("following-"), mainLoad);
  assert.match(src, /Promise\.all\(\[load\("following-snapshot\.json"\), load\("following-run\.json"\)\]\)\.catch\(/);
});

test("following sample run is synthetic and masked", () => {
  assert.equal(followingRun.recent.length <= 12, true);
  assert.ok(followingRun.recent.every((s) => /^@.\u2022{5}.$/.test(s.handle_masked)));
});
