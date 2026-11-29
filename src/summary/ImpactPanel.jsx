import { ArrowRight } from 'lucide-react';
import { number, percent } from '@/followers/labels';

export default function ImpactPanel({ impact }) {
  return <section className="panel page-stack">
    <div><h2>Impact of removing identified bots</h2><p>{number(impact.removed)} of the {number(impact.identified)} accounts inside look-alike rings carry no protection, so a removal would take them and their shared connections with them.</p></div>
    <div className="impact-figure">
      <div><strong>{number(impact.before)}</strong><span className="count-label">followers today</span></div>
      <ArrowRight className="impact-arrow" aria-hidden="true" />
      <div><strong>{number(impact.after)}</strong><span className="count-label">after removal</span></div>
      <p>{number(impact.removed)} fewer ({percent(impact.removed, impact.before)})</p>
    </div>
    <div className="impact-track" aria-hidden="true"><span style={{ width: percent(impact.after, impact.before) }} /><span style={{ width: percent(impact.removed, impact.before) }} /></div>
    <div className="summary-stats">
      <div><strong>{number(impact.removed)}</strong><span>bot accounts removed</span></div>
      <div><strong>{number(impact.rings)}</strong><span>rings collapsed</span></div>
      <div><strong>{number(impact.pairs)}</strong><span>shared pairs deleted</span></div>
      <div><strong>{number(impact.kept)}</strong><span>protected followers kept</span></div>
    </div>
    <p className="table-note">The largest ring holds {number(impact.largest)} followers. Nothing is deleted here: the practice review records simulated decisions.</p>
  </section>;
}