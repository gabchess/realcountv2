import { Link } from '@tanstack/react-router';
import { number } from '@/followers/labels';
import { featureLabels } from '@/groups/featureLabels';

export default function SummaryRings({ groups }) {
  return <section className="panel">
    <div className="section-heading"><h2>Look-alike groups</h2><Link to="/network">Open the network</Link></div>
    <table className="tier-table"><thead><tr><th>Shared traits</th><th>Followers</th><th>Pairs</th></tr></thead>
      <tbody>{groups.map((group) => <tr key={group.id}>
        <th scope="row"><Link to="/groups/$groupId" params={{ groupId: group.id }}>{group.features.slice(0, 2).map((feature) => featureLabels[feature.relation]).join(' and ')}</Link></th>
        <td>{number(group.size)}</td><td>{number(group.pairs)}</td>
      </tr>)}</tbody></table>
    <p className="table-note">Each group is a connected block of followers sharing at least two trait families.</p>
  </section>;
}