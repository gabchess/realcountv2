import { createFileRoute } from '@tanstack/react-router';
import GraphGate from '@/graph/GraphGate';
import NetworkPage from '@/network/NetworkPage';

export const Route = createFileRoute('/network')({
  validateSearch: (search) => ({ cluster: typeof search.cluster === 'string' ? search.cluster : undefined }),
  head: () => ({ meta: [{ title: 'Bot clusters | RealCount' }, { name: 'description', content: 'Every bot cluster in one graph, with each shared pair drawn and the traits it shares.' }] }),
  component: NetworkRoute,
});

function NetworkRoute() {
  const { cluster } = Route.useSearch();
  return <GraphGate><NetworkPage key={cluster || 'all'} initialCluster={cluster ?? null} /></GraphGate>;
}