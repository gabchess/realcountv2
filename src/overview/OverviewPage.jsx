import { useEffect, useState } from 'react';
import { useServerFn } from '@tanstack/react-start';
import { Button } from '@/components/ui/button';
import { followerStats, listFollowers, markRemoved } from '@/lib/server-fns';
import ImportPanel from './ImportPanel';
import SummaryCards from './SummaryCards';
import BandTable from './BandTable';
import FollowerTable from './FollowerTable';

const FILTERS = [
  ['', 'All'],
  ['likely_bot', 'Likely bots'],
  ['possible_bot', 'Possible bots'],
  ['unlikely_bot', 'Unlikely bots'],
];

export default function OverviewPage() {
  const statsFn = useServerFn(followerStats);
  const pageFn = useServerFn(listFollowers);
  const markFn = useServerFn(markRemoved);
  const [stats, setStats] = useState(null);
  const [rows, setRows] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [tier, setTier] = useState('');
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [importing, setImporting] = useState(false);

  const loadRows = async (nextTier, from = null) => {
    const data = { limit: 50 };
    if (nextTier) data.tier = nextTier;
    if (from) data.cursor = from;
    const page = await pageFn({ data });
    setRows((current) => (from ? [...current, ...page.items] : page.items));
    setCursor(page.next_cursor ?? null);
    setHasMore(Boolean(page.has_more));
  };

  const refresh = async (nextTier = tier) => {
    setBusy(true);
    try {
      const next = await statsFn();
      setStats(next);
      if (next.total) await loadRows(nextTier);
      else {
        setRows([]);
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

  const choose = async (value) => {
    setTier(value);
    setBusy(true);
    try {
      await loadRows(value);
    } catch (cause) {
      setError(cause?.message ?? 'That filter failed.');
    } finally {
      setBusy(false);
    }
  };

  const mark = async (id, removed) => {
    setRows((current) => current.map((row) => (row.id === id ? { ...row, removed } : row)));
    await markFn({ data: { id, removed } });
    setStats(await statsFn());
  };

  if (busy && !stats) return <section className="panel" role="status">Reading your follower list...</section>;
  if (error) {
    return <section className="panel error-panel" role="alert"><h2>Your followers did not load</h2><p>{error}</p><Button onClick={() => refresh()}>Try again</Button></section>;
  }

  const empty = !stats || stats.total === 0;
  return <div className="page-stack">
    <div className="page-heading">
      <div>
        <h1>Your followers</h1>
        <p>Each account is scored on how active it is and on whether it has any tie to your network.</p>
      </div>
      {!empty && <Button variant="outline" onClick={() => setImporting((open) => !open)}>{importing ? 'Close import' : 'Replace my list'}</Button>}
    </div>
    {(empty || importing) && <ImportPanel compact={!empty} onImported={() => { setImporting(false); refresh(); }} />}
    {!empty && <>
      <SummaryCards stats={stats} />
      <BandTable bands={stats.bands} total={stats.total} />
      <section className="panel page-stack">
        <div className="ring-tools">
          <div className="cluster-actions" role="group" aria-label="Filter followers">
            {FILTERS.map(([value, label]) => <Button key={label} variant={tier === value ? 'default' : 'outline'} onClick={() => choose(value)}>{label}</Button>)}
          </div>
          <span className="table-note">{rows.length} shown</span>
        </div>
        <FollowerTable items={rows} onMark={mark} />
        {hasMore && <Button variant="outline" onClick={() => loadRows(tier, cursor)} disabled={busy}>Load more</Button>}
      </section>
    </>}
  </div>;
}