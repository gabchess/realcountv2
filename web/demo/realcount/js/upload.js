// Turn an uploaded CSV or JSON file into the X-shaped snapshot realcount/audit.py reads.
// The file never leaves the browser.
const MAX_ROWS = 20000;
const INT = /^[0-9]+$/;

export function parseCsv(text) {
  const rows = [];
  let row = [], cell = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') { cell += '"'; i++; }
      else if (ch === '"') quoted = false;
      else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(cell); rows.push(row); row = []; cell = "";
    } else cell += ch;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  const [head, ...body] = rows.filter((r) => r.some((c) => c.trim() !== ""));
  if (!head) return [];
  const keys = head.map((k) => k.trim().toLowerCase());
  return body.map((r) => Object.fromEntries(keys.map((k, i) => [k, r[i] ?? ""])));
}

const bool = (v) => (v === true || v === false ? v : /^(true|1|yes)$/i.test(String(v ?? "").trim()));
const int = (v) => (Number.isInteger(v) ? v : INT.test(String(v ?? "").trim()) ? Number(v) : undefined);

/** One flat row (username, bio, created_at, followers, following, posts, default_avatar, last_post_at,
 *  mutual, verified, protected) to an X API v2 user. A missing column stays missing. */
export function fromFlat(row, index, posts) {
  const user = { id: "u" + index, username: String(row.username ?? row.handle ?? "").replace(/^@/, "") };
  if ("bio" in row) user.description = row.bio ?? "";
  if (row.created_at) user.created_at = String(row.created_at).trim();
  user.public_metrics = {};
  for (const [from, to] of [["followers", "followers_count"], ["following", "following_count"], ["posts", "post_count"]]) {
    const n = int(row[from]);
    if (n !== undefined) user.public_metrics[to] = n;
  }
  if ("default_avatar" in row && String(row.default_avatar).trim() !== "") {
    user.profile_image_url = bool(row.default_avatar) ? "default_profile_images/" : "custom";
  }
  if (row.last_post_at) {
    const id = String(index + 1);
    user.most_recent_post_id = id;
    posts.push({ id, created_at: String(row.last_post_at).trim() });
  }
  // A missing or blank guard column stays missing, so the account is kept rather than offered.
  if ("mutual" in row && String(row.mutual).trim() !== "") {
    user.connection_status = bool(row.mutual) ? ["following", "followed_by"] : ["followed_by"];
  }
  for (const key of ["verified", "protected"]) {
    if (key in row && String(row[key]).trim() !== "") user[key] = bool(row[key]);
  }
  return user;
}

export function toSnapshot(text, filename, now = new Date()) {
  const fetched_at = now.toISOString();
  let rows;
  if (/\.json$/i.test(filename) || /^\s*[[{]/.test(text)) {
    const data = JSON.parse(text);
    if (data && Array.isArray(data.users)) {
      if (data.users.length > MAX_ROWS) throw new Error("Use a file with at most " + MAX_ROWS + " followers.");
      return { fetched_at: data.fetched_at || fetched_at, users: data.users, posts: data.posts || [] };
    }
    if (!Array.isArray(data)) throw new Error("Use a JSON array of followers or an object with a users array.");
    rows = data;
  } else {
    rows = parseCsv(text);
  }
  if (!rows.length) throw new Error("No followers found in the file.");
  if (rows.length > MAX_ROWS) throw new Error("Use a file with at most " + MAX_ROWS + " followers.");
  const posts = [];
  return { fetched_at, users: rows.map((r, i) => fromFlat(r, i, posts)), posts };
}
