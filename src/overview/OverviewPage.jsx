import { useEffect, useState } from 'react';
import { useServerFn } from '@tanstack/react-start';
import { Button } from '@/components/ui/button';
import { exportSummaryToSheet, followerStats, listFollowers, markRemoved, markRemovedMany } from '@/lib/server-fns';
import ImportPanel from './ImportPanel';
import SummaryMetrics from './SummaryMetrics';
import ClusterList from './ClusterList';
import BotAccounts from './BotAccounts';

const countOf = (rows, key) => rows.find((row) => row.tier === key)?.count ?? 0;

export default function OverviewPage() {
  const statsFn = useServerFn(followerStats);
  const pageFn = useServerFn(listFollowers);
  const markFn = useServerFn(markRemoved);
  const markManyFn = useServerFn(markRemovedMany);
  const sheetFn = useServerFn(exportSummaryToSheet);
  const [stats, setStats] = useState(null);
  const [bots, setBots] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [sort, setSort] = useState('score_desc');
  const [selected, setSelected] = useState([]);
  const [busy, setBusy] = useState(true);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [importing, setImporting] = useState(false);
  const [sheetBusy, setSheetBusy] = useState(false);
  const [sheetUrl, setSheetUrl] = useState('');
  const [sheetError, setSheetError] = useState('');

  const loadBots = async (from = null, nextSort = sort) => {
    const data = { tier: 'likely_bot', limit: 100, sort: nextSort };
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

  const changeSort = async (value) => {
    setSort(value);
    setBusy(true);
    try {
      await loadBots(null, value);
    } catch (cause) {
      setError(cause?.message ?? 'That sort failed.');
    } finally {
      setBusy(false);
    }
  };

  const unfollow = async (item) => {
    setBusyId(item.id);
    setNotice('');
    try {
      await markFn({ data: { id: item.id, removed: true } });
      setBots((current) => current.filter((row) => row.id !== item.id));
      setSelected((current) => current.filter((id) => id !== item.id));
      setStats(await statsFn());
      setNotice(`Removed @${item.username}.`);
    } finally {
      setBusyId(null);
    }
  };

  const unfollowSelected = async () => {
    if (!selected.length) return;
    const ids = selected;
    setBusy(true);
    setNotice('');
    try {
      await markManyFn({ data: { ids } });
      setBots((current) => current.filter((row) => !ids.includes(row.id)));
      setSelected([]);
      setStats(await statsFn());
      setNotice(`Removed ${ids.length} account${ids.length === 1 ? '' : 's'}.`);
    } finally {
      setBusy(false);
    }
  };

  const exportSheet = async () => {
    setSheetBusy(true);
    setSheetError('');
    setSheetUrl('');
    try {
      const result = await sheetFn();
      setSheetUrl(result.url);
      setNotice(`Sheet created with ${result.rows} flagged accounts.`);
    } catch (cause) {
      setSheetError(cause?.message ?? 'The sheet could not be created.');
    } finally {
      setSheetBusy(false);
    }
  };

  const toggle = (id) => setSelected((current) => (current.includes(id) ? current.filter((value) => value !== id) : [...current, id]));
  const allSelected = bots.length > 0 && bots.every((row) => selected.includes(row.id));
  const toggleAll = () => setSelected(allSelected ? [] : bots.map((row) => row.id));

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
      {!empty && <div className="cluster-actions">
        <Button onClick={exportSheet} disabled={sheetBusy}>{sheetBusy ? 'Sending...' : 'Send summary to Google Sheet'}</Button>
        <Button variant="outline" onClick={() => setImporting((open) => !open)}>{importing ? 'Close import' : 'Replace my list'}</Button>
      </div>}
    </div>
    {(empty || importing) && <ImportPanel compact={!empty} onImported={() => { setImporting(false); refresh(); }} />}
    {!empty && <>
      <SummaryMetrics total={stats.total} bots={likely} />
      {(sheetUrl || sheetError) && <section className="panel page-stack">
        {sheetUrl && <p><a href={sheetUrl} target="_blank" rel="noreferrer">Open the new sheet</a></p>}
        {sheetError && <p className="notice error-panel">{sheetError}</p>}
      </section>}
      <ClusterList bands={stats.bands} total={stats.total} />
      <section className="panel page-stack">
        <BotAccounts
          items={bots}
          onUnfollow={unfollow}
          busyId={busyId}
          selected={selected}
          onToggle={toggle}
          onToggleAll={toggleAll}
          allSelected={allSelected}
        />
        <div className="ring-tools">
          <label className="field-label">Sort by score
            <select value={sort} onChange={(event) => changeSort(event.target.value)}>
              <option value="score_desc">Highest score first</option>
              <option value="score_asc">Lowest score first</option>
            </select>
          </label>
          <div className="cluster-actions">
            <Button variant="destructive" onClick={unfollowSelected} disabled={!selected.length || busy}>
              {selected.length ? `Unfollow ${selected.length} selected` : 'Unfollow selected'}
            </Button>
          </div>
        </div>
        {hasMore && <Button variant="outline" onClick={() => loadBots(cursor)} disabled={busy}>Load more</Button>}
        {notice && <p className="table-note" role="status">{notice}</p>}
      </section>
    </>}
  </div>;
}