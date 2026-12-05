import { useEffect, useState } from 'react';
import { useServerFn } from '@tanstack/react-start';
import { Button } from '@/components/ui/button';
import { followerStats, listFollowers, markRemoved } from '@/lib/server-fns';
import ImportPanel from './ImportPanel';
import SummaryMetrics from './SummaryMetrics';
import ClusterList from './ClusterList';
import BotAccounts from './BotAccounts';

const countOf = (rows, key) => rows.find((row) => row.tier === key)?.count ?? 0;

export default function OverviewPage() {
  const statsFn = useServerFn(followerStats);
  const pageFn = useServerFn(listFollowers);
  const markFn = useServerFn(markRemoved);
  const [stats, setStats] = useState(null);
  const [bots, setBots] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [busy, setBusy] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [importing, setImporting] = useState(false);

  const loadBots = async (from = null) => {
    const data = { tier: 'likely_bot', limit: 100 };
    if (from) data.cursor = from;
    const page = await pageFn({ data });
    setBots((current) => (from ? [...current, ...page.items] : page.items));
    setCursor(page.next_cursor ?? null);
    setHasMore(Boolean(page.has_more));
  };

  const refresh = async () => {
    setBusy(true);
    try {
      const next = await statsFn();
      setStats(next);
      if (next.total) await loadBots();
      else {
        setBots([]);
        setCursor(null);
        setHasMore(false);
      }
      setError('');
    } catch (cause) {
      setError(cause?.message ?? 'Your followers could not load.');
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const unfollow = async (item) => {
    setBusyId(item.id);
    setNotice('');
    try {
      await markFn({ data: { id: item.id, removed: true } });
      setBots((current) => current.filter((row) => row.id !== item.id));
      setStats(await statsFn());
      setNotice(`Removed @${item.username}.`);
    } finally {
      setBusyId(null);
    }
  };

  if (busy && !stats) return <section className="panel" role="status">Reading your follower list...</section>;
  if (error) {
    return <section className="panel error-panel" role="alert"><h2>Your followers did not load</h2><p>{error}</p><Button onClick={() => refresh()}>Try again</Button></section>;
  }

  const empty = !stats || stats.total === 0;
  const likely = stats ? countOf(stats.tiers, 'likely_bot') : 0;
  return <div className="page-stack">
    <div className="page-heading">
      <div>
        <h1>Your followers</h1>
        <p>Scored on activity and on whether the account has any tie to your network.</p>
      </div>
      {!empty && <Button variant="outline" onClick={() => setImporting((open) => !open)}>{importing ? 'Close import' : 'Replace my list'}</Button>}
    </div>
    {(empty || importing) && <ImportPanel compact={!empty} onImported={() => { setImporting(false); refresh(); }} />}
    {!empty && <>
      <SummaryMetrics total={stats.total} bots={likely} />
      <ClusterList bands={stats.bands} total={stats.total} />
      <section className="panel page-stack">
        <div className="section-heading"><h2>Flagged accounts</h2><span>{bots.length} shown</span></div>
        <BotAccounts items={bots} onUnfollow={unfollow} busyId={busyId} />
        {hasMore && <Button variant="outline" onClick={() => loadBots(cursor)} disabled={busy}>Load more</Button>}
        {notice && <p className="table-note" role="status">{notice}</p>}
      </section>
    </>}
  </div>;
}