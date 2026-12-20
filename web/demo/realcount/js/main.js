// Boot: load the static JSON, bind the views, wire toggles, graph ledger and file upload.
import { classes, flaggedFor, ledger, progress, recencyBars, flagBars, stoppedDetail } from "./selectors.js";
import { bind, barList, runLog, classLegend } from "./views.js";
import { draw } from "./unit-chart.js";
import { reveal } from "./reveal.js";
import { fmt, dateLabel } from "./format.js";
import { toSnapshot } from "./upload.js";
import { scoreRows, summarize } from "./audit.js";
import { followingBuckets, followingCandidateCount, followingRunLog } from "./following.js";
import { renderGraphLedger } from "./graph-ledger.js";

const BASE = "/realcount/data/";
const $ = (s) => document.querySelector(s);
const STATES = ["loading", "ready", "empty", "stopped", "done"];
let currentClasses = null;
let cleanPreview = false;

async function load(name) {
  const res = await fetch(BASE + name);
  if (!res.ok) throw new Error(name + " " + res.status);
  return res.json();
}

function renderAudit(snapshot, rules, sourceLabel) {
  const c = classes(snapshot);
  const l = ledger(snapshot);
  currentClasses = c;
  bind(document, {
    source: sourceLabel,
    snapshotAt: dateLabel(snapshot.as_of),
    total: fmt(l.total),
    flagged: fmt(l.flagged),
    notFlaggedTotal: fmt(l.notFlagged),
    approved: l.approved == null ? "" : fmt(l.approved),
    kept: l.kept == null ? "" : fmt(l.kept),
    guarded: fmt(snapshot.guarded_flagged || 0),
    inactive60: fmt(snapshot.inactive_60_or_more),
    likelyBot: fmt(snapshot.likely_bot),
    both: fmt(snapshot.both_rules),
    scoring: rules.schema,
    ...classLegend(c, l.total),
  });
  $("#units").setAttribute("aria-label", `${fmt(l.total)} followers: ${fmt(c.notFlagged)} not flagged, ${fmt(c.inactiveOnly)} inactive 60+ days only, ${fmt(c.bot)} likely bots`);
  barList($("#recency"), recencyBars(snapshot));
  barList($("#flags"), flagBars(snapshot, rules));
  wireToggles(snapshot);
  reveal($("#count"), $("#count-status"), l.total, l.notFlagged, (lit) => draw($("#units"), c, { lit, cleanPreview }));
}

function wireToggles(snapshot) {
  const buttons = [...document.querySelectorAll("[data-rule]")];
  const update = () => {
    const active = Object.fromEntries(buttons.map((b) => [b.dataset.rule, b.getAttribute("aria-pressed") === "true"]));
    $("#flagged-live").textContent = fmt(flaggedFor(snapshot, active));
    $("#both-note").hidden = !(active.inactive && active.bot);
  };
  buttons.forEach((b) => {
    b.onclick = () => { b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true")); update(); };
  });
  update();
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

function renderRun(run, forced) {
  const state = forced === "stopped" || forced === "done" ? forced : run.state;
  const p = progress(run);
  document.body.dataset.run = state;
  const labels = { running: "In progress", stopped: "Stopped", done: "Done" };
  bind(document, {
    runState: labels[state] || state,
    done: fmt(p.done),
    listSize: fmt(p.size),
    pace: run.pace_text,
    stopReason: run.stop_reason || "kill switch",
  });
  $("#stopped-detail").textContent = stoppedDetail(run);
  const bar = $("#run-progress");
  bar.setAttribute("aria-valuenow", String(p.done));
  bar.setAttribute("aria-valuemax", String(p.size));
  bar.firstElementChild.style.width = (p.ratio * 100).toFixed(2) + "%";
  runLog($("#run-log"), run);
}

function renderFollowing(snapshot, run) {
  const section = $("#following");
  if (!section) return;
  const guards = snapshot.guardrails || {};
  const total = snapshot.total_following || 0;
  const unresolved = snapshot.unresolved_latest_post || 0;
  const active = Math.max(0, total - (snapshot.confirmed_inactive || 0) - unresolved);
  bind(section, {
    followingTotal: fmt(total),
    followingActive: fmt(active),
    followingInactive: fmt(snapshot.confirmed_inactive || 0),
    followingUnresolved: fmt(unresolved),
    followingMutuals: fmt(guards.mutual || 0),
    followingVerified: fmt(guards.verified || 0),
    followingProtected: fmt(guards.protected || 0),
  });
  barList($("#following-buckets"), followingBuckets(snapshot));
  const buttons = [...section.querySelectorAll("[data-fguard]")];
  const update = () => {
    const activeGuards = Object.fromEntries(buttons.map((b) => [b.dataset.fguard, b.getAttribute("aria-pressed") === "true"]));
    $("#following-candidates-live").textContent = fmt(followingCandidateCount(snapshot, activeGuards));
  };
  buttons.forEach((b) => {
    b.onclick = () => { b.setAttribute("aria-pressed", String(b.getAttribute("aria-pressed") !== "true")); update(); };
  });
  update();
  if (run) {
    const labels = { running: "In progress", stopped: "Stopped", done: "Done" };
    bind(section, {
      followingRunState: labels[run.state] || run.state,
      followingDone: fmt(run.done || 0),
      followingListSize: fmt(run.list_size || 0),
      followingPace: run.pace_text || "",
    });
    followingRunLog($("#following-run-log"), run);
  }
}

function wireUpload(rules, owner) {
  const input = $("#upload");
  const error = $("#upload-error");
  input.addEventListener("change", async () => {
    error.textContent = "";
    const file = input.files?.[0];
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
    const [followingData, graphData] = await Promise.all([following, graphPromise]);
    const section = $("#following");
    if (followingData) renderFollowing(...followingData);
    else if (section) section.hidden = true;
    const graphSection = $("#graph-ledger");
    if (graphData && graphSection) renderGraphLedger(graphSection, graphData);
    else if (graphSection) graphSection.hidden = true;
    wireUpload(rules, snapshot);
    document.body.dataset.state = "ready";
  } catch (e) {
    document.body.dataset.state = "empty";
    $("#empty-reason").textContent = "The snapshot did not load.";
  }
}

main();
