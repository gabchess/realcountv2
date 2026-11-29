import { Link } from '@tanstack/react-router';
import { Menu, RotateCcw, Network } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem } from '@/components/ui/dropdown-menu';
import { useGraph } from '@/graph/GraphProvider';

const pages = [['/', 'Overview'], ['/network', 'Network'], ['/groups', 'Groups'], ['/review', 'Review'], ['/dashboard', 'Result']];
export default function AppHeader() {
  const { reset, status } = useGraph();
  return <header className="app-header"><div className="container header-row">
    <Link to="/" className="brand"><Network aria-hidden="true" />RealCount</Link>
    <span className="demo-badge">Fictional data</span>
    <nav className="desktop-nav" aria-label="Main">{pages.map(([to, label], index) => <Link key={to} to={to} activeProps={{ className: 'nav-link active' }} inactiveProps={{ className: 'nav-link' }} activeOptions={{ exact: to === '/' }}><span className="nav-step" aria-hidden="true">{index + 1}</span>{label}</Link>)}</nav>
    <Button className="desktop-reset" variant="ghost" disabled={status === 'loading'} onClick={reset}><RotateCcw aria-hidden="true" />Reset demo</Button>
    <div className="mobile-menu"><DropdownMenu><DropdownMenuTrigger asChild><Button variant="outline"><Menu aria-hidden="true" />Menu</Button></DropdownMenuTrigger><DropdownMenuContent align="end">
      {pages.map(([to, label], index) => <DropdownMenuItem key={to} asChild><Link to={to}><span className="nav-step" aria-hidden="true">{index + 1}</span>{label}</Link></DropdownMenuItem>)}
      <DropdownMenuItem onSelect={reset} disabled={status === 'loading'}>Reset demo</DropdownMenuItem>
    </DropdownMenuContent></DropdownMenu></div>
  </div></header>;
}