// Browser port of realcount/signals.py score_account. Constants come from data/rules.json, which
// "python scripts/make_web_demo.py" generates from the Python module; tests/fixtures/scoring-parity.json
// holds the Python results this port must reproduce (web/demo/tests/parity.test.mjs).

const DAY_MS = 86400000;
const CLOCK = "(?:[01][0-9]|2[0-3])(?::?[0-5][0-9](?::?[0-5][0-9](?:[.,][0-9]{1,6})?)?)?";
const TIME = new RegExp("^(" + CLOCK + ")(Z|([+-])(" + CLOCK + "))$");
const DATE = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;
const WORD = "[\\p{L}\\p{N}_]";
const escapeRe = (text) => text.replace(/[.*+?^$|()[\]\\{}]/g, "\\$&");

function clockParts(text) {
  const digits = text.replace(/:/g, "");
  const [whole, frac = ""] = digits.split(/[.,]/);
  const h = +whole.slice(0, 2), m = +(whole.slice(2, 4) || 0), s = +(whole.slice(4, 6) || 0);
  return { h, m, s, ms: Math.floor(+(frac.padEnd(6, "0")) / 1000) };
}

/** Timezone-aware ISO time to epoch ms, or null (date-only and naive times are rejected, as in Python). */
export function timestamp(value) {
  if (typeof value !== "string") return null;
  const cut = value.indexOf("T");
  if (cut < 0) return null;
  const date = DATE.exec(value.slice(0, cut));
  const time = TIME.exec(value.slice(cut + 1));
  if (!date || !time) return null;
  const [y, mo, d] = [+date[1], +date[2], +date[3]];
  const c = clockParts(time[1]);
  const local = Date.UTC(y, mo - 1, d, c.h, c.m, c.s, c.ms);
  const check = new Date(local);
  if (check.getUTCFullYear() !== y || check.getUTCMonth() !== mo - 1 || check.getUTCDate() !== d) return null;
  let offset = 0;
  if (time[2] !== "Z") {
    const o = clockParts(time[4]);
    offset = (time[3] === "+" ? 1 : -1) * (((o.h * 60 + o.m) * 60 + o.s) * 1000 + o.ms);
  }
  return local - offset;
}

export const metric = (v) => (Number.isInteger(v) && v >= 0 ? v : null);

/** Score one observation ({username, bio, created_at, followers, following, posts, default_avatar, last_post_at}). */
export function scoreAccount(obs, asOfMs, rules) {
  const flags = [];
  const posts = metric(obs.posts);
  const created = timestamp(obs.created_at);
  const last = timestamp(obs.last_post_at);
  const validLast = last !== null && last <= asOfMs && (created === null || (created <= last && created <= asOfMs));
  if (posts === 0) flags.push("never_posted");
  else if (validLast && asOfMs - last > 90 * DAY_MS) flags.push("dormant_90d");
  const activity = posts === 0 || validLast ? "known" : "unknown";
  if (obs.default_avatar === true) flags.push("default_avatar");
  if (typeof obs.bio === "string") {
    if (!obs.bio.trim()) flags.push("empty_bio");
    const bio = obs.bio.toLowerCase();
    const hit = rules.lexicon.some((p) =>
      new RegExp("(?<!" + WORD + ")" + escapeRe(p) + "(?!" + WORD + ")", "u").test(bio));
    if (hit) flags.push("spam_bio");
  }
  if (typeof obs.username === "string" && /^[A-Za-z]+[0-9]{6,}$/.test(obs.username)) flags.push("digit_handle");
  const followers = metric(obs.followers), following = metric(obs.following);
  if (followers !== null && following !== null) {
    const ratio = followers ? following / followers : null;
    if ((following > 2000 && followers < 50) || (ratio !== null && ratio > 40)) flags.push("follow_farm");
  }
  if (created !== null && asOfMs - created >= 0 && asOfMs - created < 30 * DAY_MS) flags.push("brand_new");
  const dimOf = Object.fromEntries(rules.signals.map((s) => [s.code, s.dimension]));
  const dimensions = [...new Set(flags.map((f) => dimOf[f]))].sort();
  const score = flags.length;
  let tier = "healthy";
  if (score >= rules.threshold && dimensions.length >= rules.min_dimensions) tier = "low_signal";
  else if (dimensions.length === 1 && dimensions[0] === "activity") tier = "dormant";
  return { flags, score, dimensions, tier, activity };
}
