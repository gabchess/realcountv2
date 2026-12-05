const DAY = 86400000;
const PROMO = ['giveaway', 'dm for promo', 'crypto signals', 'onlyfans'];

export const SIGNAL_LABELS = {
  outside_network: 'Outside your network',
  dormant: 'No post in 90+ days',
  never_posted: 'Never posted',
  no_photo: 'No profile photo',
  empty_bio: 'Empty bio',
  promo_bio: 'Promo-style bio',
  digit_handle: 'Handle ends in 6+ digits',
  follow_farm: 'Follows thousands, few followers',
  brand_new: 'Account under 30 days old',
};

export const TIER_LABELS = {
  likely_bot: 'Likely bot',
  possible_bot: 'Possible bot',
  unlikely_bot: 'Unlikely bot',
};

const count = (value) => (typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : null);
const moment = (value) => {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
};

export function activityOf(account, asOf) {
  if (count(account.posts) === 0) return 'never_posted';
  const last = moment(account.last_post_at);
  if (!last) return 'unknown';
  return (asOf - last) / DAY > 90 ? 'dormant' : 'active';
}

export function networkOf(account) {
  if (account.in_network === true) return 'inside';
  if (account.in_network === false) return 'outside';
  return 'unknown';
}

export function scoreFollower(account, asOf = new Date()) {
  const activity = activityOf(account, asOf);
  const network = networkOf(account);
  const signals = [];
  let score = 0;
  if (network === 'outside') {
    score += 50;
    signals.push('outside_network');
  }
  if (activity === 'dormant') {
    score += 30;
    signals.push('dormant');
  }
  if (activity === 'never_posted') {
    score += 30;
    signals.push('never_posted');
  }
  const profile = [];
  if (account.default_avatar === true) profile.push('no_photo');
  if (typeof account.bio === 'string' && !account.bio.trim()) profile.push('empty_bio');
  if (typeof account.bio === 'string' && PROMO.some((phrase) => account.bio.toLowerCase().includes(phrase))) profile.push('promo_bio');
  if (typeof account.username === 'string' && /^[A-Za-z]+\d{6,}$/.test(account.username)) profile.push('digit_handle');
  const followers = count(account.followers);
  const following = count(account.following);
  if (followers !== null && following !== null && ((following > 2000 && followers < 50) || (followers > 0 && following / followers > 40))) profile.push('follow_farm');
  const created = moment(account.account_created_at);
  if (created && asOf - created < 30 * DAY && asOf >= created) profile.push('brand_new');
  score += Math.min(20, profile.length * 5);
  signals.push(...profile);
  const tier = score >= 80 ? 'likely_bot' : score >= 50 ? 'possible_bot' : 'unlikely_bot';
  return { activity, network, band: `${network}:${activity}`, score, tier, signals };
}