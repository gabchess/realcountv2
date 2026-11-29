import { useState } from 'react';
import { Link } from '@tanstack/react-router';
import { ArrowRight, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import { number } from '@/followers/labels';
import NetworkFigure from './NetworkFigure';
import RingTraits from './RingTraits';

const total = (groups, pick) => groups.reduce((sum, group) => sum + pick(group), 0);

export default function NetworkPage() {
  const query = useGraphQuery('network');
  const groups = query.data;
  const [hidden, setHidden] = useState([]);
  const [selected, setSelected] = useState(null);
  const hiddenIds = new Set(hidden);
  const visible = groups ? groups.filter((group) => !hiddenIds.has(group.id)) : [];
  const selectedRing = groups ? groups.find((group) => group.id === selected) : null;
  const toggle = (id) => {
    setHidden((current) => (current.includes(id) ? current.filter((value) => value !== id) : [...current, id]));
    setSelected((current) => (current === id ? null : current));
  };
  const focus = (id) => setSelected((current) => (current === id ? null : id));
  return <QueryState query={query}>{groups && <div className="page-stack">
    <div className="page-heading"><div><h1>Connection network</h1><p>Every pair of followers linked by at least two shared profile details.</p></div><Button asChild><Link to="/groups">Open groups<ArrowRight aria-hidden="true" /></Link></Button></div>
    <section className="panel page-stack">
      <div className="network-stats">
        <div><strong>{number(total(visible, (group) => group.members.length))}</strong><span>followers shown</span></div>
        <div><strong>{number(total(visible, (group) => group.edges.length))}</strong><span>linked pairs</span></div>
        <div><strong>{number(total(visible, (group) => group.members.filter((member) => member.protected).length))}</strong><span>protected inside rings</span></div>
      </div>
      <div className="ring-tools">
        <p className="table-note">Select a ring to read its shared traits, or hide rings to compare the rest.</p>
        <Button variant="outline" onClick={() => { setHidden([]); setSelected(null); }} disabled={!hidden.length && !selected}>Show all rings</Button>
      </div>
      <NetworkFigure groups={groups} hidden={hiddenIds} selected={selected} onSelect={focus} />
      {selectedRing && <section className="panel ring-traits"><RingTraits ring={selectedRing} onClose={() => setSelected(null)} /></section>}
      <ul className="network-list">{groups.map((group) => <li key={group.id}>
        <Link to="/groups/$groupId" params={{ groupId: group.id }}><strong>{group.members.length} followers</strong><span>{number(group.edges.length)} pairs</span></Link>
        <span className="ring-actions">
          <span className="network-protected"><ShieldCheck aria-hidden="true" />{group.members.filter((member) => member.protected).length} protected</span>
          <Button variant="outline" onClick={() => toggle(group.id)} aria-pressed={hiddenIds.has(group.id)}>{hiddenIds.has(group.id) ? 'Show ring' : 'Hide ring'}</Button>
        </span>
      </li>)}</ul>
    </section>
  </div>}</QueryState>;
}