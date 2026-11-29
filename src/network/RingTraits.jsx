import { Button } from '@/components/ui/button';
import FeatureTable from '@/groups/FeatureTable';
import { number } from '@/followers/labels';

export default function RingTraits({ ring, index, hidden, onToggle, onClose }) {
  const strength = typeof ring.strength === 'number' ? `, averaging ${ring.strength.toFixed(1)} shared traits per pair` : '';
  const protectedCount = ring.members.filter((member) => member.protected).length;
  return <>
    <div className="section-heading"><h2>Bot cluster {index}: shared profile traits</h2><span className="cluster-actions"><Button variant="outline" onClick={onToggle} aria-pressed={hidden}>{hidden ? 'Show in graph' : 'Hide from graph'}</Button><Button variant="ghost" onClick={onClose}>Clear selection</Button></span></div>
    <p>{number(ring.members.length)} followers, {number(ring.edges.length)} linked pairs, {number(protectedCount)} protected{strength}.</p>
    <FeatureTable features={ring.features} pairs />
    <p className="table-note">Every pair in this bot cluster shares at least two of these trait families.</p>
  </>;
}