// Pure selectors and view helpers for the Following (>30d inactive) cleanup section.

// [key, label, tone]; tone is one of the CSS tones views.js:barList() knows (real, inactive, bot).
export const FOLLOWING_BUCKETS = [
  ["lt30", "Active (<= 30 days)", "real"],
  ["active", "Active (within threshold)", "real"],
  ["inactive_le30", "Inactive, up to 30 days", "inactive"],
  ["31_90", "31 to 90 days", "inactive"],
  ["91_180", "91 to 180 days", "inactive"],
  ["181_365", "181 to 365 days", "inactive"],
  ["365plus", "Over 365 days", "inactive"],
  ["zero_tweet", "Zero posts", "bot"],
  ["unresolved_post", "Unresolved post", "bot"],
];

/** Bar rows in the shape views.js:barList() reads: { label, value, tone }. */
export function followingBuckets(snap) {
  const b = snap.buckets || {};
  return FOLLOWING_BUCKETS
    .filter(([key]) => key in b)
    .map(([key, label, tone]) => ({ key, label, value: b[key] || 0, tone }));
}

const LEGACY_KEYS = {
  none: "unfollow_all",
  mutuals: "protect_mutuals",
  mutuals_verified: "protect_mutuals_and_verified",
  mutuals_verified_protected: "protect_mutuals_verified_and_protected",
};

/** Scenario key for the toggle state, matching realcount.following.guardrail_key(). */
export function guardrailKey(guards) {
  const parts = [["mutuals", guards.protectMutuals], ["verified", guards.protectVerified],
    ["protected", guards.protectProtected]].filter(([, on]) => on).map(([name]) => name);
  return parts.length ? parts.join("_") : "none";
}

/** Candidate count for any of the 8 toggle combinations. */
export function followingCandidateCount(snap, guards) {
  const g = snap.guardrail_scenarios || {};
  const key = guardrailKey(guards);
  if (key in g) return g[key];
  const legacy = LEGACY_KEYS[key];
  if (legacy && legacy in g) return g[legacy];
  return key === "none" ? snap.confirmed_inactive ?? 0 : 0;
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
