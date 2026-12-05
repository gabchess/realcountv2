const ALIASES = {
  username: ['username', 'handle', 'screen_name', 'user', 'account'],
  display_name: ['display_name', 'name'],
  external_id: ['external_id', 'id', 'user_id', 'rest_id'],
  bio: ['bio', 'description'],
  account_created_at: ['account_created_at', 'created_at', 'joined', 'account_created'],
  followers: ['followers', 'followers_count'],
  following: ['following', 'following_count', 'friends_count'],
  posts: ['posts', 'post_count', 'tweet_count', 'statuses_count'],
  last_post_at: ['last_post_at', 'last_active', 'last_tweet_at', 'last_post'],
  default_avatar: ['default_avatar'],
  in_network: ['in_network', 'in_my_network', 'related', 'mutual'],
};

export const MAX_ROWS = 2000;

const truthy = new Set(['true', '1', 'yes', 'y', 'inside', 'in network', 'mutual']);
const falsy = new Set(['false', '0', 'no', 'n', 'outside', 'not in network', 'unrelated']);

function toBoolean(value) {
  if (typeof value === 'boolean') return value;
  if (value === null || value === undefined) return undefined;
  const text = String(value).trim().toLowerCase();
  if (truthy.has(text)) return true;
  if (falsy.has(text)) return false;
  return undefined;
}

function toNumber(value) {
  if (value === null || value === undefined || value === '') return undefined;
  const parsed = Number(String(value).replace(/[,\s]/g, ''));
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : undefined;
}

function toText(value) {
  if (value === null || value === undefined) return undefined;
  const text = String(value).trim();
  return text || undefined;
}

function pick(row, field) {
  for (const key of ALIASES[field]) {
    if (row[key] !== undefined && row[key] !== null && row[key] !== '') return row[key];
  }
  const lower = new Map(Object.keys(row).map((key) => [key.trim().toLowerCase(), row[key]]));
  for (const key of ALIASES[field]) {
    if (lower.has(key) && lower.get(key) !== '' && lower.get(key) !== null && lower.get(key) !== undefined) return lower.get(key);
  }
  return undefined;
}

function splitLine(line) {
  const cells = [];
  let cell = '';
  let quoted = false;
  for (let index = 0; index < line.length; index += 1) {
    const character = line[index];
    if (quoted) {
      if (character === '"' && line[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else if (character === '"') {
        quoted = false;
      } else {
        cell += character;
      }
    } else if (character === '"') {
      quoted = true;
    } else if (character === ',') {
      cells.push(cell);
      cell = '';
    } else {
      cell += character;
    }
  }
  cells.push(cell);
  return cells;
}

function parseCsv(text) {
  const lines = text.split(/\r?\n/).filter((line) => line.trim());
  if (lines.length < 2) return [];
  const headers = splitLine(lines[0]).map((header) => header.trim());
  return lines.slice(1).map((line) => {
    const cells = splitLine(line);
    return Object.fromEntries(headers.map((header, index) => [header, cells[index] ?? '']));
  });
}

function rowsFromJson(text) {
  const parsed = JSON.parse(text);
  if (Array.isArray(parsed)) return parsed;
  for (const key of ['accounts', 'followers', 'data', 'results', 'rows']) {
    if (Array.isArray(parsed?.[key])) return parsed[key];
  }
  throw new Error('The JSON file holds no list of accounts.');
}

export function parseExport(text, filename = '') {
  const trimmed = text.trim();
  if (!trimmed) throw new Error('The file is empty.');
  const rows = filename.toLowerCase().endsWith('.json') || trimmed.startsWith('[') || trimmed.startsWith('{')
    ? rowsFromJson(trimmed)
    : parseCsv(trimmed);
  if (!rows.length) throw new Error('No rows found in the file.');
  if (rows.length > MAX_ROWS) throw new Error(`That file has ${rows.length} rows. Split it into files of ${MAX_ROWS} or fewer.`);
  const accounts = rows.map((row) => ({
    username: toText(pick(row, 'username'))?.replace(/^@/, '')?.slice(0, 100),
    display_name: toText(pick(row, 'display_name'))?.slice(0, 200),
    external_id: toText(pick(row, 'external_id'))?.slice(0, 100),
    bio: (toText(pick(row, 'bio')) ?? '').slice(0, 2000),
    account_created_at: toText(pick(row, 'account_created_at')),
    followers: toNumber(pick(row, 'followers')),
    following: toNumber(pick(row, 'following')),
    posts: toNumber(pick(row, 'posts')),
    last_post_at: toText(pick(row, 'last_post_at')),
    default_avatar: toBoolean(pick(row, 'default_avatar')),
    in_network: toBoolean(pick(row, 'in_network')),
  }));
  const valid = accounts.filter((account) => account.username);
  if (!valid.length) throw new Error('No username column found. Expected a column named username or handle.');
  return { accounts: valid, skipped: accounts.length - valid.length };
}