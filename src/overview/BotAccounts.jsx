import { Button } from '@/components/ui/button';
import { number } from '@/followers/labels';
import { SIGNAL_LABELS } from '@/lib/score';

export default function BotAccounts({ items, onUnfollow, busyId, selected = [], onToggle, onToggleAll, allSelected }) {
  if (!items.length) return <p className="table-note">No account is flagged as a likely bot right now.</p>;
  return <>
    <div className="section-heading">
      <h2>Flagged accounts</h2>
      <div className="cluster-actions">
        <label className="check-label"><input type="checkbox" checked={allSelected} onChange={onToggleAll} />Select all</label>
        <span className="table-note">{selected.length} selected</span>
      </div>
    </div>
    <ul>
      {items.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-3">
        <div className="flex min-w-0 items-center gap-3">
          <input type="checkbox" className="h-5 w-5 shrink-0 accent-primary" checked={selected.includes(item.id)} onChange={() => onToggle(item.id)} aria-label={`Select @${item.username}`} />
          <div className="min-w-0">
            <a href={`https://x.com/${item.username}`} target="_blank" rel="noreferrer" className="break-all font-medium">@{item.username}</a>
            <p className="text-xs text-muted-foreground">{(item.signals ?? []).map((code) => SIGNAL_LABELS[code] ?? code).join(' · ') || 'No signals recorded'}</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-xs text-muted-foreground tabular-nums">{number(item.score)}/100</span>
          <Button variant="destructive" onClick={() => onUnfollow(item)} disabled={busyId === item.id}>{busyId === item.id ? 'Removing...' : 'Unfollow'}</Button>
        </div>
      </li>)}
    </ul>
  </>;
}