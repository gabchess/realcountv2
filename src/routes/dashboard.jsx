import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import Summary from '@/summary/Summary';
export const Route = createFileRoute('/dashboard')({ head: () => ({ meta: [{ title: 'Audit summary | RealCount' }, { name: 'description', content: 'The headline numbers from the fictional follower audit in one place.' }] }), component: () => <GraphGate><Summary /></GraphGate> });