import { Link } from '@tanstack/react-router';
import { ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import useGraphQuery from '@/graph/useGraphQuery';
import QueryState from '@/components/QueryState';
import { utc } from '@/followers/labels';
import buildReport from './report';
import SummaryStats from './SummaryStats';
import SummaryRings from './SummaryRings';
import ImpactPanel from './ImpactPanel';

export default function Summary() {
  const query = useGraphQuery('summary');
  const data = query.data;
  const report = data ? buildReport(data.overview, data.impact, data.history) : null;
  return <QueryState query={query}>{data && <div className="page-stack">
    <div className="page-heading"><div><h1>The result</h1><p>What removing the accounts behind the clusters changes, measured on <time dateTime={data.overview.referenceTime}>{utc(data.overview.referenceTime)}</time>.</p></div><Button asChild><Link to="/network">Back to the clusters<ArrowRight aria-hidden="true" /></Link></Button></div>
    <ImpactPanel report={report} />
    <SummaryStats overview={data.overview} />
    <SummaryRings groups={data.overview.groups} />
    <section className="panel"><h2>Where to look next</h2><div className="group-links"><Link to="/network">Compare the clusters in the network</Link><Link to="/groups">Browse every cluster</Link><Link to="/review">Practice another removal</Link></div></section>
  </div>}</QueryState>;
}