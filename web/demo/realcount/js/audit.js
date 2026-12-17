// Browser port of realcount/audit.py: X-shaped follower rows to scored rows and an AuditSnapshot.
import { scoreAccount, timestamp } from "./scoring.js";

const SNOWFLAKE_EPOCH_MS = 1288834974657n;
const INACTIVE = new Set(["60_179", "180_364", "365plus", "never_posted"]);
const RECENCY = ["lt30", "30_59", "60_179", "180_364", "365plus", "never_posted", "unknown", "protected_unknown"];

const postCount = (m) => ("post_count" in m ? m.post_count : m.tweet_count);
// null when the guard was not observed, so an unknown guard keeps the account (as in realcount/audit.py).
export const isMutual = (u) =>
  Array.isArray(u.connection_status) && u.connection_status.every((v) => typeof v === "string")
    ? u.connection_status.includes("following") : null;
const observedBool = (v) => (typeof v === "boolean" ? v : null);

export function lastPost(user, postTimes) {
  const id = user.most_recent_post_id;
  if (typeof id !== "string" || !/^[0-9]+$/.test(id)) return null;
  if (Object.hasOwn(postTimes, id)) return postTimes[id];
  return new Date(Number((BigInt(id) >> 22n) + SNOWFLAKE_EPOCH_MS)).toISOString();
}

export function observation(user, lastPostAt) {
  const m = user.public_metrics || {};
  const image = user.profile_image_url;
  return {
    username: user.username, bio: user.description, created_at: user.created_at,
    followers: m.followers_count, following: m.following_count, posts: postCount(m),
    default_avatar: typeof image === "string" ? image.includes("default_profile_images") : null,
    last_post_at: lastPostAt,
  };
}

export function recencyBucket(user, lastPostAt, asOfMs) {
  if (postCount(user.public_metrics || {}) === 0) return "never_posted";
  const last = timestamp(lastPostAt);
  if (last === null) return user.protected ? "protected_unknown" : "unknown";
  const days = (asOfMs - last) / 86400000;
  for (const [limit, bucket] of [[30, "lt30"], [60, "30_59"], [180, "60_179"], [365, "180_364"]]) {
    if (days < limit) return bucket;
  }
  return "365plus";
}

export function botClass(scored, rules) {
  if (scored.tier === "low_signal") return "likely_bot";
  const dimOf = Object.fromEntries(rules.signals.map((s) => [s.code, s.dimension]));
  return scored.flags.some((f) => dimOf[f] !== "activity") ? "suspicious" : "real_looking";
}

export function scoreRows(snapshot, rules) {
  const asOf = timestamp(snapshot.fetched_at);
  if (asOf === null) throw new Error("fetched_at must be a timezone-aware ISO time");
  const postTimes = Object.fromEntries((snapshot.posts || []).map((p) => [p.id, p.created_at]));
  return snapshot.users.map((user) => {
    const last = lastPost(user, postTimes);
    const scored = scoreAccount(observation(user, last), asOf, rules);
    const recency = recencyBucket(user, last, asOf);
    return {
      id: user.id, username: user.username, verified: observedBool(user.verified), protected: observedBool(user.protected),
      mutual: isMutual(user), recency, inactive_60: INACTIVE.has(recency), score: scored.score,
      tier: scored.tier, flags: scored.flags, bot_class: botClass(scored, rules),
    };
  });
}

const isFlagged = (r) => r.bot_class === "likely_bot" || r.inactive_60;
const isKept = (r) => [r.mutual, r.verified, r.protected].some((v) => v !== false);
const count = (rows, test) => rows.reduce((n, r) => n + (test(r) ? 1 : 0), 0);

export function summarize(rows, snapshotUtc) {
  const likely = count(rows, (r) => r.bot_class === "likely_bot");
  const inactive = count(rows, (r) => r.inactive_60);
  const both = count(rows, (r) => r.inactive_60 && r.bot_class === "likely_bot");
  const flags = new Map();
  for (const r of rows) for (const f of r.flags) flags.set(f, (flags.get(f) || 0) + 1);
  return {
    owner_handle: null, snapshot_utc: snapshotUtc, total_audited: rows.length,
    inactive_60: inactive, likely_bot: likely, likely_bot_and_inactive_60: both,
    flagged: inactive + likely - both, not_flagged: rows.length - (inactive + likely - both),
    mutuals: count(rows, (r) => r.mutual === true), verified: count(rows, (r) => r.verified === true),
    protected: count(rows, (r) => r.protected === true),
    flagged_guarded: count(rows, (r) => isFlagged(r) && isKept(r)),
    removal_pool: count(rows, (r) => isFlagged(r) && !isKept(r)),
    recency: Object.fromEntries(RECENCY.map((b) => [b, count(rows, (r) => r.recency === b)])),
    flag_counts: Object.fromEntries([...flags].sort((a, b) => b[1] - a[1])),
  };
}
