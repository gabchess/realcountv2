import { Button } from '@/components/ui/button';
import FeatureTable from '@/groups/FeatureTable';
import { number } from '@/followers/labels';

export default function RingTraits({ ring, onClose }) {
  const strength = typeof ring.strength === 'number' ? `, averaging ${ring.strength.toFixed(1)} shared traits per pair` : '';
  return <>
    <div className="section-heading"><h2>Shared profile traits</h2><Button variant="ghost" onClick={onClose}>Clear selection</Button></div>
    <p>{number(ring.members.length)} followers, {number(ring.edges.length)} linked pairs{strength}.</p>
    <FeatureTable features={ring.features} pairs />
    <p className="table-note">Every pair in this ring shares at least two of these trait families.</p>
  </>;
}