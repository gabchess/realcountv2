import { number } from '@/followers/labels';

const NETWORKS = [
  ['outside', 'Outside my network'],
  ['inside', 'In my network'],
  ['unknown', 'Network unknown'],
];

const ACTIVITIES = [
  ['active', 'Active recently'],
  ['dormant', 'Quiet 90+ days'],
  ['never_posted', 'Never posted'],
  ['unknown', 'Activity unknown'],
];

export default function BandTable({ bands, total }) {
  const counts = new Map((bands ?? []).map((row) => [row.band, row.count]));
  const cell = (network, activity) => counts.get(`${network}:${activity}`) ?? 0;
  return <section className="panel page-stack">
    <div className="section-heading"><h2>Activity against network ties</h2><span>{number(total)} followers</span></div>
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr>
            <th className="py-2 pr-3 text-left font-normal text-muted-foreground">Network tie</th>
            {ACTIVITIES.map(([key, label]) => <th key={key} className="px-3 py-2 text-right font-normal text-muted-foreground">{label}</th>)}
          </tr>
        </thead>
        <tbody>
          {NETWORKS.map(([network, label]) => <tr key={network} className="border-t border-border">
            <th scope="row" className="py-2 pr-3 text-left font-normal">{label}</th>
            {ACTIVITIES.map(([activity]) => <td key={activity} className="px-3 py-2 text-right tabular-nums">{number(cell(network, activity))}</td>)}
          </tr>)}
        </tbody>
      </table>
    </div>
    <p className="table-note">Likely bots sit where an account is outside your network and has gone quiet. Network unknown means the export carried no tie for those accounts.</p>
  </section>;
}