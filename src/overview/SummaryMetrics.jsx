import { number, percent } from '@/followers/labels';

export default function SummaryMetrics({ total, bots }) {
  return <section className="panel">
    <div className="grid gap-6 sm:grid-cols-2">
      <div>
        <span className="count">{number(total)}</span>
        <span className="count-label">followers</span>
      </div>
      <div>
        <span className="count">{number(bots)}</span>
        <span className="count-label">estimated bots, {percent(bots, total)} of followers</span>
      </div>
    </div>
  </section>;
}