export default function removalImpact(overview) {
  const identified = overview.covered;
  const kept = overview.groupProtected;
  const removed = identified - kept;
  return {
    identified,
    kept,
    removed,
    rings: overview.groups.length,
    largest: overview.groups[0]?.size ?? 0,
    pairs: overview.groups.reduce((sum, group) => sum + group.pairs, 0),
    before: overview.followers,
    after: overview.followers - removed,
  };
}