import { Button } from '@/components/ui/button';
import { number } from '@/followers/labels';
import { featureLabels } from '@/groups/featureLabels';

export default function ClusterList({ groups, hidden, selected, onSelect, onToggle }) {
  return <ul className="cluster-list">{groups.map((group, index) => {
    const protectedCount = group.members.filter((member) => member.protected).length;
    return <li key={group.id} className={`cluster-card ${selected === group.id ? 'selected' : ''} ${hidden.has(group.id) ? 'hidden-cluster' : ''}`.trim()}>
      <button type="button" className="cluster-head" aria-pressed={selected === group.id} onClick={() => onSelect(group.id)}>
        <strong>Bot cluster {index + 1}</strong>
        <span>{number(group.members.length)} followers, {number(group.edges.length)} linked pairs, {number(protectedCount)} protected</span>
      </button>
      <div className="feature-list">{group.features.slice(0, 3).map((feature) => <span key={feature.relation}>{featureLabels[feature.relation]}</span>)}</div>
      <div className="cluster-actions">
        <Button variant="outline" onClick={() => onToggle(group.id)} aria-pressed={hidden.has(group.id)}>{hidden.has(group.id) ? 'Show in graph' : 'Hide from graph'}</Button>
        <span className="table-note">{selected === group.id ? 'Traits open above' : 'Select to read every trait'}</span>
      </div>
    </li>;
  })}</ul>;
}