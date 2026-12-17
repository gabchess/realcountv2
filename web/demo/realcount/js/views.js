// DOM writers. Each takes plain data and the element it owns.
import { fmt, pct } from "./format.js";

export function bind(root, values) {
  root.querySelectorAll("[data-bind]").forEach((el) => {
    if (el.dataset.bind in values) el.textContent = values[el.dataset.bind];
  });
}

export function barList(el, rows) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  el.replaceChildren(...rows.map((r) => {
    const row = document.createElement("div");
    row.className = "bar";
    row.innerHTML = '<span class="bar-label"></span><span class="bar-track"><i></i></span><span class="bar-value num"></span>';
    row.querySelector(".bar-label").textContent = r.label;
    row.querySelector("i").className = "tone-" + r.tone;
    row.querySelector("i").style.width = ((100 * r.value) / max).toFixed(2) + "%";
    row.querySelector(".bar-value").textContent = fmt(r.value);
    return row;
  }));
}

const RESULT = { removed: "removed", check_needed: "check needed" };

export function runLog(el, run) {
  if (!run.recent.length) {
    el.innerHTML = '<tr><td colspan="5" class="empty">No steps yet. They appear once the approved list starts.</td></tr>';
    return;
  }
  el.replaceChildren(...run.recent.map((s) => {
    const tr = document.createElement("tr");
    for (const [text, cls] of [[String(s.seq), "num"], [s.handle_masked, "num"], [s.wait_s + " s", "num r"],
      [s.done_at_brt + " BRT", "num hide-sm"], [RESULT[s.result] || s.result, "result-" + s.result]]) {
      const td = document.createElement("td");
      td.className = cls;
      td.textContent = text;
      tr.append(td);
    }
    return tr;
  }));
}

export function classLegend(values, total) {
  return {
    notFlagged: fmt(values.notFlagged), notFlaggedPct: pct(values.notFlagged, total),
    inactiveOnly: fmt(values.inactiveOnly), inactiveOnlyPct: pct(values.inactiveOnly, total),
    bot: fmt(values.bot), botPct: pct(values.bot, total),
  };
}
