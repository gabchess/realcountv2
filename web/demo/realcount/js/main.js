// Entry point: load the static snapshots, render, and wire the rule toggles, graph ledger and upload.
import { reveal } from "./reveal.js";
import { draw } from "./unit-chart.js";
import { fmt, shortDate } from "./format.js";
import { classes, flagRows, flaggedFor, ledger, progress, recencyRows, stoppedDetail } from "./selectors.js";
import { barList, bind, classLegend, runLog } from "./views.js";
import { followingBuckets, followingCandidateCount, unfollowLog } from "./following.js";
import { scoreRows, summarize } from "./audit.js";
import { toSnapshot } from "./upload.js";
import { renderGraphLedger } from "./graph-ledger.js";

const DATA = new URL("../data/", import.meta.url);
const $ = (sel) => document.querySelector(sel);
const STATES = ["loading", "empty", "running", "done", "stopped"];
let currentClasses = null;
let cleanPreview = false;

async function load(name) {
  const res = await fetch(new URL(name, DATA));
  if (!res.ok) throw new Error(name + " " + res.status);
  return res.json();
}

function renderAudit(s, rules, source) {
  const c = classes(s);
  const l = ledger(s);
  currentClasses = c;
  bind(document, {
    ...classLegend(c, s.total_audited), total: fmt(s.total_audited), flagged: fmt(l.flagged),
    notFlaggedTotal: fmt(l.notFlagged), approved: fmt(l.approved), kept: fmt(l.kept), guarded: fmt(l.guarded),
    inactive60: fmt(s.inactive_60), likelyBot: fmt(s.likely_bot), both: fmt(s.likely_bot_and_inactive_60),
    snapshotAt: shortDate(s.snapshot_utc), source,
    scoring: rules.module + " " + rules.version,
  });
  const canvas = $("#units");
  canvas.setAttribute("aria-label", fmt(s.total_audited) + " followers: " + fmt(c.notFlagged) + " not flagged, "
    + fmt(c.inactiveOnly) + " inactive 60+ days only, " + fmt(c.bot) + " likely bots");
  reveal({ digits: $("#count"), status: $("#count-status"), from: s.total_audited, to: s.not_flagged,
    onFrame: (lit) => draw(canvas, c, { lit, cleanPreview }) });
  barList($("#recency"), recencyRows(s));
  barList($("#flags"), flagRows(s, rules));
  syncRules(s);
  document.querySelectorAll(".toggle[data-rule]").forEach((t) => { t.onclick = () => {
    t.setAttribute("aria-pressed", String(t.getAttribute("aria-pressed") !== "true"));
    syncRules(s);
  }; });
  window.onresize = () => draw(canvas, c, { lit: 1, cleanPreview });
}

function wireCensusPreview() {
  const btnBefore = $("#btn-before");
  const btnClean = $("#btn-clean");
  const note = $("#units-note");
  if (!btnBefore || !btnClean) return;
  const setMode = (isClean) => {
    cleanPreview = isClean;
    btnBefore.setAttribute("aria-pressed", String(!isClean));
    btnClean.setAttribute("aria-pressed", String(isClean));
    if (note) {
      note.textContent = isClean
        ? "Clean census preview: flagged ticks faded; scores are heuristics."
        : "One tick per follower. Scores are heuristics.";
    }
    if (currentClasses) draw($("#units"), currentClasses, { lit: 1, cleanPreview });
  };
  btnBefore.addEventListener("click", () => setMode(false));
  btnClean.addEventListener("click", () => setMode(true));
}

function syncRules(s) {
  const on = Object.fromEntries([...document.querySelectorAll(".toggle[data-rule]")]
    .map((t) => [t.dataset.rule, t.getAttribute("aria-pressed") === "true"]));
  $("#flagged-live").textContent = fmt(flaggedFor(s, on));
  $("#both-note").hidden = !(on.inactive && on.bot);
}

function renderRun(run, forced) {
  const state = forced || run.state;
  document.body.dataset.run = state;
  const p = progress(state === "done" ? { ...run, done: run.list_size } : run);
  const label = { idle: "Not started", running: "In progress", done: "Finished", stopped: "Stopped", empty: "Not started", loading: "Waiting" };
  bind(document, { runState: label[state] || state, done: fmt(p.done), listSize: fmt(p.size),
    remaining: fmt(p.remaining), failed: fmt(run.failed), pace: run.pace_text,
    stopReason: run.stop_reason || "kill switch" });
  $("#stopped-detail").textContent = stoppedDetail(run);
  document.body.dataset.stillBlocked = String(stoppedDetail(run) !== "Every account on the list is finished.");
  const bar = $("#run-progress");
  bar.setAttribute("aria-valuenow", String(p.done));
  bar.setAttribute("aria-valuemax", String(p.size));
  bar.querySelector("i").style.width = Math.max(state === "idle" ? 0 : 1, 100 * p.ratio) + "%";
  runLog($("#run-log"), state === "empty" || state === "idle" ? { recent: [] } : run);
}

function renderFollowing(fsnap, frun) {
  if (!fsnap) return;
  const wi = fsnap.within_inactive || {};
  bind(document, {
    followingTotal: fmt(fsnap.total_following),
    followingActive: fmt(fsnap.active),
    followingInactive: fmt(fsnap.confirmed_inactive),
    followingUnresolved: fmt(fsnap.unresolved_post),
    followingMutuals: fmt(wi.mutuals || 0),
    followingVerified: fmt(wi.verified || 0),
    followingProtected: fmt(wi.protected || 0),
  });
  barList($("#following-buckets"), followingBuckets(fsnap));
  const syncFGuards = () => {
    const g = Object.fromEntries([...document.querySelectorAll(".toggle[data-fguard]")]
      .map((t) => [t.dataset.fguard, t.getAttribute("aria-pressed") === "true"]));
    $("#following-candidates-live").textContent = fmt(followingCandidateCount(fsnap, g));
  };
  syncFGuards();
  document.querySelectorAll(".toggle[data-fguard]").forEach((t) => {
    t.onclick = () => {
      t.setAttribute("aria-pressed", String(t.getAttribute("aria-pressed") !== "true"));
      syncFGuards();
    };
  });
  if (frun) {
    const label = { idle: "Not started", running: "In progress", done: "Finished", stopped: "Stopped" };
    bind(document, {
      followingRunState: label[frun.state] || frun.state,
      followingDone: fmt(frun.done),
      followingListSize: fmt(frun.list_size),
      followingPace: frun.pace_text,
    });
    unfollowLog($("#following-run-log"), frun);
  }
}

function wireUpload(rules, owner) {
  const input = $("#upload");
  const error = $("#upload-error");
  input.addEventListener("change", async () => {
    error.textContent = "";
    const file = input.files[0];
    if (!file) return;
    try {
      const snapshot = toSnapshot(await file.text(), file.name);
      const s = summarize(scoreRows(snapshot, rules), snapshot.fetched_at);
      renderAudit({ ...s, approved_for_removal: null, flagged_kept: null }, rules, "Your file, scored in this browser");
      document.body.dataset.source = "upload";
      $("#reset").hidden = false;
      $("#audit").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    } catch (e) {
      error.textContent = e.message || "Could not read that file.";
    }
  });
  $("#reset").addEventListener("click", () => {
    renderAudit(owner, rules, "Sample: my audit, aggregate counts");
    document.body.dataset.source = "owner";
    $("#reset").hidden = true;
    input.value = "";
  });
}

async function main() {
  document.documentElement.classList.remove("nojs");
  const forced = new URLSearchParams(location.search).get("state");
  const state = STATES.includes(forced) ? forced : null;
  document.body.dataset.state = "loading";
  if (state === "loading") return;
  try {
    const [snapshot, run, rules] = await Promise.all([load("snapshot.json"), load("run.json"), load("rules.json")]);
    // The Following section and Graph Ledger load on their own, so missing optional files never blank the Followers demo.
    const following = Promise.all([load("following-snapshot.json"), load("following-run.json")]).catch(() => null);
    const graphPromise = load("graph.json").catch(() => null);
    if (state === "empty") { document.body.dataset.state = "empty"; return; }
    renderAudit(snapshot, rules, "Sample: my audit, aggregate counts");
    wireCensusPreview();
    renderRun(run, state);
    const followingData = await following;
    const section = $("#following");
    if (followingData) renderFollowing(...followingData);
    else if (section) section.hidden = true;
    wireUpload(rules, snapshot);
    document.body.dataset.state = "ready";
    // The optional Graph Ledger renders when graph.json arrives and never holds up the dashboard.
    const graphSection = $("#graph-ledger");
    graphPromise.then((graphData) => {
      if (graphData && graphSection) renderGraphLedger(graphSection, graphData);
      else if (graphSection) graphSection.hidden = true;
    });
  } catch (e) {
    document.body.dataset.state = "empty";
    $("#empty-reason").textContent = "The snapshot did not load.";
  }
}

main();
