import { number, percent } from '@/followers/labels';

const countOf = (rows, key) => rows.find((row) => row.tier === key)?.count ?? 0;

export default function SummaryCards({ stats }) {
  const likely = countOf(stats.tiers, 'likely_bot');
  const possible = countOf(stats.tiers, 'possible_bot');
  const cards = [
    ['followers', number(stats.total)],
    ['likely bots', number(likely)],
    ['possible bots', number(possible)],
    ['marked unfollowed', number(stats.removed)],
  ];
  return <section className="panel page-stack">
    <div className="summary-stats">
      {cards.map(([label, value]) => <div key={label}><strong>{value}</strong><span>{label}</span></div>)}
    </div>
    <p className="table-note">{percent(likely, stats.total)} of your followers look automated on both factors. Removing them is your call; nothing is unfollowed from here.</p>
  </section>;
}