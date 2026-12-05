import { Button } from '@/components/ui/button';
import { number } from '@/followers/labels';
import { SIGNAL_LABELS } from '@/lib/score';

export default function BotAccounts({ items, onUnfollow, busyId }) {
  if (!items.length) return <p className="table-note">No account is flagged as a likely bot right now.</p>;
  return <ul>
    {items.map((item) => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-3">
      <div className="min-w-0">
        <a href={`https://x.com/${item.username}`} target="_blank" rel="noreferrer" className="break-all font-medium">@{item.username}</a>
        <p className="text-xs text-muted-foreground">{(item.signals ?? []).map((code) => SIGNAL_LABELS[code] ?? code).join(' · ') || 'No signals recorded'}</p>
      </div>
      <div className="flex items-center gap-3">
        <span className="text-xs text-muted-foreground tabular-nums">{number(item.score)}/100</span>
        <Button variant="destructive" onClick={() => onUnfollow(item)} disabled={busyId === item.id}>{busyId === item.id ? 'Removing...' : 'Unfollow'}</Button>
      </div>
    </li>)}
  </ul>;
}