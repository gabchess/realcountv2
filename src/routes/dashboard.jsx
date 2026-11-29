import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Summary from '@/summary/Summary';
export const Route = createFileRoute('/dashboard')({ head: () => ({ meta: [{ title: 'Result | RealCount' }, { name: 'description', content: 'Followers before and after removing the bots found in the look-alike rings, with the per-ring breakdown.' }] }), component: () => <GraphGate><Summary /></GraphGate> });