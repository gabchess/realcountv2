import { Link } from '@tanstack/react-router';
import { LogOut, Network } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/lib/AuthContext';

export default function AppHeader() {
  const { user, logout, isLoadingAuth } = useAuth();
  return <header className="app-header"><div className="container header-row">
    <Link to="/" className="brand"><Network aria-hidden="true" />RealCount</Link>
    <span className="demo-badge">Private to you</span>
    {!isLoadingAuth && user && <Button className="ml-auto" variant="ghost" onClick={() => logout()}><LogOut aria-hidden="true" />Sign out</Button>}
  </div></header>;
}