// Pure selectors over AuditSnapshot and RunSnapshot. Each follower is counted once.

/** Three classes that sum to the total: not flagged, inactive only, likely bot. */
export function classes(s) {
  return {
    notFlagged: s.not_flagged,
    inactiveOnly: s.inactive_60 - s.likely_bot_and_inactive_60,
    bot: s.likely_bot,
  };
}

/** Flagged count for the active rules; accounts that match both rules count once. */
export function flaggedFor(s, rules) {
  return (rules.inactive ? s.inactive_60 : 0) + (rules.bot ? s.likely_bot : 0)
    - (rules.inactive && rules.bot ? s.likely_bot_and_inactive_60 : 0);
}

export function ledger(s) {
  return {
    total: s.total_audited, flagged: s.flagged, notFlagged: s.not_flagged,
    approved: s.approved_for_removal ?? null, kept: s.flagged_kept ?? null, guarded: s.flagged_guarded,
  };
}

export function progress(run) {
  const size = run.list_size || 0;
  const done = Math.min(run.done || 0, size);
  return { done, size, remaining: size - done, ratio: size ? done / size : 0 };
}

export const RECENCY_ROWS = [
  ["lt30", "Under 30 days", "real"], ["30_59", "30 to 59 days", "real"], ["60_179", "60 to 179 days", "inactive"],
  ["180_364", "180 to 364 days", "inactive"], ["365plus", "365+ days", "inactive"], ["never_posted", "Never posted", "inactive"],
];

export function recencyRows(s) {
  return RECENCY_ROWS.map(([key, label, tone]) => ({ label, value: s.recency[key] || 0, tone }));
}

export function flagRows(s, rules) {
  const labels = Object.fromEntries(rules.signals.map((x) => [x.code, x.label]));
  return Object.entries(s.flag_counts).map(([code, value]) => ({ label: labels[code] || code, value, tone: "bot" }));
}

/** The line under "Stopped:". Says every account is finished only when none is still blocked. */
export function stoppedDetail(run) {
  const stillBlocked = run.blocked_not_unblocked || 0;
  const needsCheck = (run.recent || []).some((s) => s.result === "check_needed");
  if (!stillBlocked && !needsCheck) return "Every account on the list is finished.";
  if (!stillBlocked) return "Some accounts need a manual check before resuming.";
  return stillBlocked === 1 ? "1 account did not finish cleanly and needs a manual check."
    : stillBlocked.toLocaleString("en-US") + " accounts did not finish cleanly and need a manual check.";
}
