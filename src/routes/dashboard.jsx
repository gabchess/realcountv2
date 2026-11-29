import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Summary from '@/summary/Summary';
export const Route = createFileRoute('/dashboard')({ head: () => ({ meta: [{ title: 'Dashboard | RealCount' }, { name: 'description', content: 'Follower count, connection metrics and the measured impact of removing identified bots.' }] }), component: () => <GraphGate><Summary /></GraphGate> });