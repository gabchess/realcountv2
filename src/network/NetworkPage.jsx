import { Link } from '@tanstack/react-router';
import { ArrowRight, ShieldCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import { number } from '@/followers/labels';
import NetworkFigure from './NetworkFigure';

const total = (groups, pick) => groups.reduce((sum, group) => sum + pick(group), 0);

export default function NetworkPage() {
  const query = useGraphQuery('network');
  const groups = query.data;
  return <QueryState query={query}>{groups && <div className="page-stack">
    <div className="page-heading"><div><h1>Connection network</h1><p>Every pair of followers linked by at least two shared profile details.</p></div><Button asChild><Link to="/groups">Open groups<ArrowRight aria-hidden="true" /></Link></Button></div>
    <section className="panel page-stack">
      <div className="network-stats">
        <div><strong>{number(total(groups, (group) => group.members.length))}</strong><span>followers in groups</span></div>
        <div><strong>{number(total(groups, (group) => group.edges.length))}</strong><span>linked pairs</span></div>
        <div><strong>{number(total(groups, (group) => group.members.filter((member) => member.protected).length))}</strong><span>protected inside groups</span></div>
      </div>
      <NetworkFigure groups={groups} />
      <ul className="network-list">{groups.map((group) => <li key={group.id}>
        <Link to="/groups/$groupId" params={{ groupId: group.id }}><strong>{group.members.length} followers</strong><span>{number(group.edges.length)} pairs</span></Link>
        <span className="network-protected"><ShieldCheck aria-hidden="true" />{group.members.filter((member) => member.protected).length} protected</span>
      </li>)}</ul>
    </section>
  </div>}</QueryState>;
}