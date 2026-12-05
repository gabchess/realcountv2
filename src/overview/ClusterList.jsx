import { number, percent } from '@/followers/labels';

const BOT_BANDS = [
  ['outside:dormant', 'Outside my network, quiet 90+ days'],
  ['outside:never_posted', 'Outside my network, never posted'],
];

export default function ClusterList({ bands, total }) {
  const counts = new Map((bands ?? []).map((row) => [row.band, row.count]));
  const rows = BOT_BANDS.map(([band, label]) => ({ band, label, count: counts.get(band) ?? 0 })).filter((row) => row.count > 0);
  return <section className="panel page-stack">
    <div className="section-heading"><h2>Bot clusters</h2><span>{rows.length} found</span></div>
    {rows.length
      ? <ul>{rows.map((row) => <li key={row.band} className="flex flex-wrap items-center justify-between gap-3 border-t border-border py-3">
        <span>{row.label}</span>
        <span className="text-sm text-muted-foreground tabular-nums">{number(row.count)} accounts, {percent(row.count, total)}</span>
      </li>)}</ul>
      : <p className="table-note">No cluster has formed: no account is both outside your network and inactive.</p>}
  </section>;
}