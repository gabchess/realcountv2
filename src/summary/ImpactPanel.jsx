import { Link } from '@tanstack/react-router';
import { ArrowRight } from 'lucide-react';
import { number, percent, utc } from '@/followers/labels';
import { featureLabels } from '@/groups/featureLabels';
import CopySummary from './CopySummary';

export default function ImpactPanel({ report }) {
  const { impact, rings, simulated, lastRun } = report;
  return <section className="panel page-stack">
    <div className="section-heading"><div><h2>Removal summary</h2><p>{number(impact.removed)} of the {number(impact.identified)} accounts inside look-alike rings carry no protection, so a removal takes them and their shared connections with them.</p></div><CopySummary report={report} /></div>
    <div className="impact-figure">
      <div><strong>{number(impact.before)}</strong><span className="count-label">followers today</span></div>
      <ArrowRight className="impact-arrow" aria-hidden="true" />
      <div><strong>{number(impact.after)}</strong><span className="count-label">after removal</span></div>
      <p>{number(impact.removed)} fewer ({percent(impact.removed, impact.before)})</p>
    </div>
    <div className="impact-track" aria-hidden="true"><span style={{ width: percent(impact.after, impact.before) }} /><span style={{ width: percent(impact.removed, impact.before) }} /></div>
    <div className="summary-stats">
      <div><strong>{number(impact.removed)}</strong><span>bot accounts removed</span></div>
      <div><strong>{number(impact.rings)}</strong><span>bot clusters collapsed</span></div>
      <div><strong>{number(impact.pairs)}</strong><span>shared pairs deleted</span></div>
      <div><strong>{number(impact.kept)}</strong><span>protected followers kept</span></div>
    </div>
    <table className="tier-table"><thead><tr><th>Bot cluster, largest first, as drawn on the network page</th><th>Members</th><th>Removable</th></tr></thead>
      <tbody>{rings.map((ring) => <tr key={ring.id}>
        <th scope="row"><Link to="/network" search={{ cluster: ring.id }}>{ring.name}</Link><span className="tier-label">{ring.traits.map((relation) => featureLabels[relation]).join(' and ')}</span></th>
        <td>{number(ring.size)}</td><td>{number(ring.removable)}</td>
      </tr>)}</tbody></table>
    <p className="table-note">{simulated ? `Practice run: ${number(simulated)} simulated block${simulated === 1 ? '' : 's'} on ${utc(lastRun)}, real removals 0.` : 'No practice run yet: the numbers above are the analysis result.'} <Link to="/review">Open the review</Link></p>
  </section>;
}