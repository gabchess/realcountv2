import { Link } from '@tanstack/react-router';
import { ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useGraph } from '@/graph/GraphProvider';
import { utc } from '@/followers/labels';
import SummaryStats from './SummaryStats';
import SummaryRings from './SummaryRings';
import ImpactPanel from './ImpactPanel';
import removalImpact from './impact';

export default function Summary() {
  const { overview } = useGraph();
  return <div className="page-stack">
    <div className="page-heading"><div><h1>Dashboard</h1><p>Fictional follower audit at <time dateTime={overview.referenceTime}>{utc(overview.referenceTime)}</time>.</p></div><Button asChild><Link to="/review">Practice a review<ArrowRight aria-hidden="true" /></Link></Button></div>
    <ImpactPanel impact={removalImpact(overview)} />
    <SummaryStats overview={overview} />
    <SummaryRings groups={overview.groups} />
    <section className="panel"><h2>Where to look next</h2><div className="group-links"><Link to="/groups">Browse every group</Link><Link to="/network">Compare rings in the network</Link><Link to="/review">Practice approving a removal</Link></div></section>
  </div>;
}