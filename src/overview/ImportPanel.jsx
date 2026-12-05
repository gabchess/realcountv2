import { useState } from 'react';
import { useServerFn } from '@tanstack/react-start';
import { Button } from '@/components/ui/button';
import { importFollowers } from '@/lib/server-fns';
import { MAX_ROWS, parseExport } from '@/lib/parseExport';
import { scoreFollower } from '@/lib/score';
import { number } from '@/followers/labels';

export default function ImportPanel({ onImported, compact = false }) {
  const save = useServerFn(importFollowers);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  const choose = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError('');
    setNote('');
    try {
      const { accounts, skipped } = parseExport(await file.text(), file.name);
      const scored = accounts.map((account) => ({ ...account, ...scoreFollower(account) }));
      const result = await save({ data: { accounts: scored, source: file.name.slice(0, 80) } });
      setNote(`${number(result.imported)} accounts scored${skipped ? `, ${number(skipped)} rows without a handle skipped` : ''}.`);
      await onImported();
    } catch (cause) {
      setError(cause?.message ?? 'That file could not be read.');
    } finally {
      setBusy(false);
      event.target.value = '';
    }
  };

  return <section className="panel page-stack">
    <div>
      <h2>{compact ? 'Replace your follower list' : 'Load your followers'}</h2>
      <p>Upload the CSV or JSON your own tools produce, one row per follower. The file is scored on upload and stored privately to your account.</p>
    </div>
    <ul className="table-note">
      <li>Required: a username or handle column.</li>
      <li>Optional: display_name, bio, followers, following, posts, last_post_at, account_created_at, default_avatar.</li>
      <li>For the network factor: in_network, true or false.</li>
    </ul>
    {compact && <p className="table-note">Uploading again replaces the current list.</p>}
    <div className="cluster-actions">
      <input id="follower-export" type="file" accept=".csv,.json,text/csv,application/json" className="hidden" onChange={choose} disabled={busy} />
      <Button asChild><label htmlFor="follower-export" className="cursor-pointer">{busy ? 'Reading and scoring...' : 'Choose a file'}</label></Button>
      <span className="table-note">Up to {number(MAX_ROWS)} rows per file.</span>
    </div>
    {note && <p className="notice success-notice">{note}</p>}
    {error && <p className="notice error-panel">{error}</p>}
  </section>;
}