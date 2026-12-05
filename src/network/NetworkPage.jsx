import { useEffect, useRef, useState } from 'react';
import { Link } from '@tanstack/react-router';
import { ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import { number } from '@/followers/labels';
import NetworkFigure from './NetworkFigure';
import RingTraits from './RingTraits';
import ClusterList from './ClusterList';

const total = (groups, pick) => groups.reduce((sum, group) => sum + pick(group), 0);

export default function NetworkPage({ initialCluster = null }) {
  const query = useGraphQuery('network');
  const groups = query.data;
  const [hidden, setHidden] = useState([]);
  const [selected, setSelected] = useState(initialCluster);
  const traitsRef = useRef(null);
  useEffect(() => {
    if (selected && traitsRef.current) traitsRef.current.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [selected]);
  const hiddenIds = new Set(hidden);
  const visible = groups ? groups.filter((group) => !hiddenIds.has(group.id)) : [];
  const selectedRing = groups ? groups.find((group) => group.id === selected) ?? null : null;
  const numberOf = (id) => (groups ? groups.findIndex((group) => group.id === id) + 1 : 0);
  const select = (id) => setSelected((current) => (current === id ? null : id));
  const toggleHidden = (id) => {
    setHidden((current) => (current.includes(id) ? current.filter((value) => value !== id) : [...current, id]));
    setSelected((current) => (current === id ? null : current));
  };
  return <QueryState query={query}>{groups && <div className="page-stack">
    <div className="page-heading"><div><h1>Bot clusters</h1><p>Followers sharing at least two profile traits, drawn as one graph. Select a cluster to read the traits it shares.</p></div><Button asChild><Link to="/groups">Read the evidence<ArrowRight aria-hidden="true" /></Link></Button></div>
    <section className="panel page-stack">
      <div className="network-stats">
        <div><strong>{number(total(visible, (group) => group.members.length))}</strong><span>followers shown</span></div>
        <div><strong>{number(total(visible, (group) => group.edges.length))}</strong><span>linked pairs</span></div>
        <div><strong>{number(total(visible, (group) => group.members.filter((member) => member.protected).length))}</strong><span>protected inside clusters</span></div>
      </div>
      <div className="ring-tools">
        <p className="table-note">Select a cluster to read its shared traits, or hide clusters to compare the rest.</p>
        <Button variant="outline" onClick={() => { setHidden([]); setSelected(null); }} disabled={!hidden.length && !selected}>Show all clusters</Button>
      </div>
      <NetworkFigure groups={groups} hidden={hiddenIds} selected={selected} onSelect={select} />
      {selectedRing && <section ref={traitsRef} className="panel ring-traits"><RingTraits ring={selectedRing} index={numberOf(selectedRing.id)} hidden={hiddenIds.has(selectedRing.id)} onToggle={() => toggleHidden(selectedRing.id)} onClose={() => setSelected(null)} /></section>}
      <ClusterList groups={groups} hidden={hiddenIds} selected={selected} onSelect={select} onToggle={toggleHidden} />
    </section>
  </div>}</QueryState>;
}