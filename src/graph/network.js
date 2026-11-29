import execute from './execute.js';

const MEMBERS = 'MATCH (a:Account)-[:MEMBER_OF]->(r:Ring) RETURN a.id AS id, a.tier AS tier, a.score AS score, r.id AS ring ORDER BY ring, id';
const PAIRS = 'MATCH (a:Account)-[:LOOKS_LIKE]->(b:Account) RETURN a.id AS source, b.id AS target ORDER BY source, target';
const RINGS = 'MATCH (r:Ring) RETURN properties(r) AS ring';

export default function readNetwork(db) {
  const members = execute(db, MEMBERS);
  const pairs = execute(db, PAIRS);
  const rings = new Map(execute(db, RINGS).map((row) => [row.ring.id, row.ring]));
  const groups = new Map();
  for (const row of members) {
    if (!groups.has(row.ring)) {
      const ring = rings.get(row.ring) ?? {};
      groups.set(row.ring, {
        id: row.ring,
        members: [],
        edges: [],
        strength: typeof ring.strength === 'number' ? ring.strength : null,
        features: ring.support ? JSON.parse(ring.support) : [],
      });
    }
    groups.get(row.ring).members.push({ id: row.id, protected: row.tier === 'protected', score: row.score });
  }
  for (const group of groups.values()) {
    const ids = new Set(group.members.map((member) => member.id));
    group.edges = pairs.filter((pair) => ids.has(pair.source) && ids.has(pair.target)).map((pair) => [pair.source, pair.target]);
  }
  return [...groups.values()].sort((a, b) => b.members.length - a.members.length);
}