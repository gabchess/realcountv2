import removalImpact from './impact.js';
import { number, percent } from '../followers/labels.js';
import { featureLabels } from '../groups/featureLabels.js';

export default function buildReport(overview, history = []) {
  const impact = removalImpact(overview);
  const simulated = history.filter((row) => row.status === 'simulated');
  return {
    impact,
    rings: overview.groups.map((group, index) => ({
      id: group.id,
      name: `Bot cluster ${index + 1}`,
      traits: group.features.slice(0, 2).map((feature) => feature.relation),
      size: group.size,
      removable: group.size - (group.protected ?? 0),
    })),
    simulated: simulated.length,
    lastRun: simulated.map((row) => row.steps?.[0]?.at).filter(Boolean).sort().at(-1) ?? null,
  };
}

export function reportText({ impact, rings, simulated }) {
  return [
    'RealCount: follower audit on a fictional demo graph',
    `Followers today: ${number(impact.before)}`,
    `Accounts identified inside look-alike rings: ${number(impact.identified)}`,
    `Protected accounts kept: ${number(impact.kept)}`,
    `Bot accounts removed: ${number(impact.removed)}`,
    `Followers after removal: ${number(impact.after)} (${percent(impact.removed, impact.before)} fewer)`,
    `Bot clusters collapsed: ${number(rings.length)}`,
    `Shared pairs deleted: ${number(impact.pairs)}`,
    ...rings.map((ring) => `${ring.name} (${ring.traits.map((relation) => featureLabels[relation]).join(' and ')}): ${number(ring.size)} followers, ${number(ring.removable)} removable`),
    `Practice run: ${number(simulated)} simulated block${simulated === 1 ? '' : 's'}, 0 real removals`,
  ].join('\n');
}