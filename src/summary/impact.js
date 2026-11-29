const MIN_GROUP_SIZE = 5;

function hasSurvivingRing(members, adjacency) {
  if (members.size < MIN_GROUP_SIZE) return false;
  const depths = new Map();
  const edges = [];

  function visit(id, parent) {
    const depth = depths.size;
    depths.set(id, depth);
    let low = depth;
    for (const peer of adjacency.get(id) ?? []) {
      if (!members.has(peer) || peer === parent) continue;
      if (!depths.has(peer)) {
        const blockStart = edges.length;
        edges.push([id, peer]);
        const childLow = visit(peer, id);
        if (childLow === null) return null;
        low = Math.min(low, childLow);
        if (childLow >= depth) {
          const block = new Set(edges.splice(blockStart).flat());
          if (block.size >= MIN_GROUP_SIZE) return null;
        }
      } else if (depths.get(peer) < depth) {
        edges.push([id, peer]);
        low = Math.min(low, depths.get(peer));
      }
    }
    return low;
  }

  for (const id of members) {
    if (!depths.has(id) && visit(id, null) === null) return true;
  }
  return false;
}

export default function removalImpact(overview, { members, pairs }) {
  const removedIds = new Set();
  const protectedByRing = new Map();
  for (const member of members) {
    if (member.protected) {
      if (!protectedByRing.has(member.ring)) protectedByRing.set(member.ring, new Set());
      protectedByRing.get(member.ring).add(member.id);
    } else {
      removedIds.add(member.id);
    }
  }

  const adjacency = new Map();
  let deletedPairs = 0;
  for (const { source, target } of pairs) {
    if (removedIds.has(source) || removedIds.has(target)) {
      deletedPairs++;
    } else {
      if (!adjacency.has(source)) adjacency.set(source, []);
      if (!adjacency.has(target)) adjacency.set(target, []);
      adjacency.get(source).push(target);
      adjacency.get(target).push(source);
    }
  }

  const identified = overview.covered;
  const kept = overview.groupProtected;
  const removed = identified - kept;
  return {
    identified,
    kept,
    removed,
    rings: overview.groups.filter((group) => !hasSurvivingRing(protectedByRing.get(group.id) ?? new Set(), adjacency)).length,
    largest: overview.groups[0]?.size ?? 0,
    pairs: deletedPairs,
    before: overview.followers,
    after: overview.followers - removed,
  };
}