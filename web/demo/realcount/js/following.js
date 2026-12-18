// Pure selectors and view helpers for the Following (>30d inactive) cleanup section.

export const FOLLOWING_BUCKETS = [
  ["lt30", "Active (<= 30 days)"],
  ["31_90", "31 to 90 days"],
  ["91_180", "91 to 180 days"],
  ["181_365", "181 to 365 days"],
  ["365plus", "Over 365 days"],
  ["zero_tweet", "Zero posts"],
  ["unresolved_post", "Unresolved post"],
];

export function followingBuckets(snap) {
  const b = snap.buckets || {};
  return FOLLOWING_BUCKETS.map(([key, label]) => ({ key, label, n: b[key] || 0 }));
}

export function followingCandidateCount(snap, guards) {
  const g = snap.guardrail_scenarios || {};
  if (!guards.protectMutuals) return g.unfollow_all ?? snap.confirmed_inactive ?? 0;
  if (guards.protectVerified && guards.protectProtected) {
    return g.protect_mutuals_verified_and_protected ?? 0;
  }
  if (guards.protectVerified) return g.protect_mutuals_and_verified ?? 0;
  return g.protect_mutuals ?? 0;
}

export function unfollowLog(el, run) {
  if (!run || !run.recent || !run.recent.length) {
    el.innerHTML = '<tr><td colspan="4" class="empty">No unfollow steps yet. Dry-run is default until approved.</td></tr>';
    return;
  }
  el.replaceChildren(...run.recent.map((s) => {
    const tr = document.createElement("tr");
    for (const [text, cls] of [
      [String(s.seq), "num"],
      [s.handle_masked, "num"],
      [s.done_at_brt + " BRT", "num hide-sm"],
      [s.result, "result-" + (s.result === "unfollowed" ? "removed" : "check_needed")],
    ]) {
      const td = document.createElement("td");
      td.className = cls;
      td.textContent = text;
      tr.append(td);
    }
    return tr;
  }));
}
