const WIDTH = 1000;
const HEIGHT = 440;
const GAP = 90;

const radiusFor = (count) => Math.min(150, 21 * Math.sqrt(count));

function positions(members, cx, cy, r) {
  return members.map((member, index) => {
    const angle = (2 * Math.PI * index) / members.length - Math.PI / 2;
    return { ...member, x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
  });
}

export default function NetworkFigure({ groups, hidden = new Set(), selected = null, onSelect }) {
  const visible = groups.filter((group) => !hidden.has(group.id));
  if (!visible.length) return <figure className="network-figure"><p className="table-note">All rings are hidden. Use Show all rings to bring them back.</p></figure>;
  const radii = visible.map((group) => radiusFor(group.members.length));
  const span = radii.reduce((total, r) => total + 2 * r, 0) + GAP * (visible.length - 1);
  const scale = Math.min(1, (WIDTH - 80) / span);
  let cursor = (WIDTH - span * scale) / 2;
  const clusters = visible.map((group, index) => {
    const r = radii[index] * scale;
    const cluster = { group, cx: cursor + r, cy: HEIGHT / 2, r };
    cursor += 2 * r + GAP * scale;
    return cluster;
  });
  const summary = visible.map((group) => `${group.members.length} followers with ${group.edges.length} pairs`).join(', ');
  return <figure className="network-figure">
    <svg className="network-svg" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={`${visible.length} look-alike rings: ${summary}.`}>
      {clusters.map(({ group, cx, cy, r }) => {
        const nodes = positions(group.members, cx, cy, r);
        const byId = new Map(nodes.map((node) => [node.id, node]));
        const state = selected === group.id ? 'selected' : selected ? 'dimmed' : '';
        return <g key={group.id} className={`net-cluster ${state}`.trim()} tabIndex={0} role="button" aria-pressed={selected === group.id}
          aria-label={`Ring of ${group.members.length} followers, ${group.edges.length} pairs`}
          onClick={() => onSelect(group.id)}
          onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSelect(group.id); } }}>
          <circle cx={cx} cy={cy} r={r} className="net-hit" />
          <circle cx={cx} cy={cy} r={r} className="net-ring" />
          {group.edges.map(([source, target]) => {
            const from = byId.get(source);
            const to = byId.get(target);
            return from && to ? <line key={`${source}:${target}`} x1={from.x} y1={from.y} x2={to.x} y2={to.y} className="net-edge" /> : null;
          })}
          {nodes.map((node) => <circle key={node.id} cx={node.x} cy={node.y} r={node.protected ? 7 : 4} className={node.protected ? 'net-node net-protected' : 'net-node'} />)}
        </g>;
      })}
    </svg>
    <figcaption>Each dot is a follower and each line joins two followers that share at least two kinds of profile details. Select a ring to read the traits it shares. Green dots are protected followers inside the group.</figcaption>
  </figure>;
}