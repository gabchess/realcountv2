import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import NetworkPage from '@/network/NetworkPage';
export const Route = createFileRoute('/network')({ head: () => ({ meta: [{ title: 'Connection network | RealCount' }, { name: 'description', content: 'See every look-alike group in one graph, with each shared pair drawn.' }] }), component: () => <GraphGate><NetworkPage /></GraphGate> });