import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { scoreRows, summarize } from "../realcount/js/audit.js";

const read = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url), "utf8"));
const rules = read("../realcount/data/rules.json");
const fixture = read("../../../tests/fixtures/scoring-parity.json");

test("browser scorer matches realcount.signals row by row", () => {
  const rows = scoreRows(fixture.snapshot, rules);
  assert.equal(rows.length, fixture.rows.length);
  fixture.rows.forEach((want, i) => {
    const got = rows[i];
    assert.deepEqual({ id: got.id, score: got.score, tier: got.tier, flags: got.flags, bot_class: got.bot_class,
      recency: got.recency }, want, "row " + want.id);
  });
});

test("browser summary matches realcount.audit.summarize", () => {
  const rows = scoreRows(fixture.snapshot, rules);
  const got = summarize(rows, fixture.summary.snapshot_utc);
  const { scoring, ...want } = fixture.summary;
  assert.ok(scoring.version === rules.version);
  // flag_counts order only differs on ties; compare as maps
  assert.deepEqual({ ...got, flag_counts: null }, { ...want, flag_counts: null });
  assert.deepEqual(new Map(Object.entries(got.flag_counts)), new Map(Object.entries(want.flag_counts)));
});
