import { ExternalLink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { number } from '@/followers/labels';
import { SIGNAL_LABELS, TIER_LABELS } from '@/lib/score';

const TONE = {
  likely_bot: 'bg-destructive/10 text-destructive',
  possible_bot: 'bg-muted text-foreground',
  unlikely_bot: 'bg-secondary text-muted-foreground',
};

export default function FollowerTable({ items, onMark }) {
  if (!items.length) return <p className="table-note">No accounts match this filter.</p>;
  return <ul>
    {items.map((item) => <li key={item.id} className="grid gap-3 border-t border-border py-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <a href={`https://x.com/${item.username}`} target="_blank" rel="noreferrer" className="break-all font-medium">@{item.username}</a>
          <span className={`rounded-full px-2 py-0.5 text-xs ${TONE[item.tier] ?? ''}`}>{TIER_LABELS[item.tier] ?? item.tier} · {number(item.score)}</span>
          {item.removed && <span className="text-xs text-muted-foreground">marked unfollowed</span>}
        </div>
        {item.display_name && <p className="text-sm">{item.display_name}</p>}
        <p className="text-xs text-muted-foreground">{(item.signals ?? []).map((code) => SIGNAL_LABELS[code] ?? code).join(' · ') || 'No bot signals'}</p>
      </div>
      <div className="cluster-actions">
        <Button variant="outline" asChild><a href={`https://x.com/${item.username}`} target="_blank" rel="noreferrer">Unfollow on X<ExternalLink aria-hidden="true" /></a></Button>
        <Button variant={item.removed ? 'ghost' : 'secondary'} onClick={() => onMark(item.id, !item.removed)}>{item.removed ? 'Undo' : 'Mark done'}</Button>
      </div>
    </li>)}
  </ul>;
}