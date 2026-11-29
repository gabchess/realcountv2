import { number, percent, tierLabels } from '@/followers/labels';

export default function SummaryStats({ overview }) {
  const cards = [
    ['current followers', overview.followers],
    ['in look-alike groups', overview.covered],
    ['protected inside groups', overview.groupProtected],
    ['look-alike groups', overview.groups.length],
  ];
  return <section className="panel page-stack">
    <div className="summary-stats">{cards.map(([label, value]) => <div key={label}><strong>{number(value)}</strong><span>{label}</span></div>)}</div>
    <table className="tier-table"><thead><tr><th>Follower tier</th><th>Followers</th><th>Share</th></tr></thead>
      <tbody>{overview.tiers.map(({ tier, count }) => <tr key={tier}><th scope="row"><span>{tierLabels[tier]}</span><span className="bar-track" aria-hidden="true"><span style={{ width: percent(count, overview.followers) }} /></span></th><td>{number(count)}</td><td>{percent(count, overview.followers)}</td></tr>)}</tbody></table>
  </section>;
}