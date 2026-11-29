import execute from './execute.js';

export function readGroups(db) {
  const protectedByRing = new Map(execute(db, 'MATCH (a:Account)-[:MEMBER_OF]->(r:Ring) WHERE EXISTS { MATCH (a)-[:PROTECTED_BY]->() } RETURN r.id AS id, count(DISTINCT a) AS n').map((row) => [row.id, row.n]));
  return execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a MATCH (a)-[:MEMBER_OF]->(r:Ring) RETURN r.id AS id, count(DISTINCT a) AS size, r.pair_count AS pairs, r.support AS support ORDER BY size DESC, id').map((group) => ({ ...group, features: JSON.parse(group.support), protected: protectedByRing.get(group.id) ?? 0 }));
}

export function readRemovalGraph(db) {
  const members = execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a MATCH (a)-[:MEMBER_OF]->(r:Ring) RETURN a.id AS id, r.id AS ring, EXISTS { MATCH (a)-[:PROTECTED_BY]->() } AS protected');
  const pairs = execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a MATCH (a)-[:LOOKS_LIKE]->(b:Account) WHERE EXISTS { MATCH (b)-[:FOLLOWS]->(:Me) } RETURN DISTINCT a.id AS source, b.id AS target');
  return { members, pairs };
}

export default function readOverview(db) {
  const followers = execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) RETURN count(DISTINCT a) AS n')[0].n;
  const tiers = execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WITH DISTINCT a RETURN a.tier AS tier, count(a) AS count ORDER BY count DESC');
  if (tiers.reduce((total, tier) => total + tier.count, 0) !== followers) throw new Error('The follower counts are inconsistent.');
  return {
    followers, tiers, groups: readGroups(db),
    covered: execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WHERE EXISTS { MATCH (a)-[:MEMBER_OF]->(:Ring) } RETURN count(DISTINCT a) AS n')[0].n,
    groupProtected: execute(db, 'MATCH (a:Account)-[:FOLLOWS]->(:Me) WHERE EXISTS { MATCH (a)-[:MEMBER_OF]->(:Ring) } AND EXISTS { MATCH (a)-[:PROTECTED_BY]->() } RETURN count(DISTINCT a) AS n')[0].n,
    unknown: execute(db, "MATCH (a:Account)-[:FOLLOWS]->(:Me) WHERE a.activity_status='unknown' RETURN count(DISTINCT a) AS n")[0].n,
    referenceTime: execute(db, 'MATCH (m:DemoMeta) RETURN m.reference_time AS time')[0].time,
  };
}