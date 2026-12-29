/** What each solver found, drawn the way its reader would lay it out. A solver this file does not know gets plain tables. */
import { Download } from 'lucide-react';
import { useState } from 'react';
import { Button } from '../components/ui';
import { csv, metricText, title } from './solve';

type Row = Record<string, unknown>;
const heading = 'serif text-[18px]';
const rowsOf = (v: unknown): Row[] => (Array.isArray(v) && v.length > 0 && v.every((r) => r && typeof r === 'object' && !Array.isArray(r)) ? (v as Row[]) : []);

function save(name: string, rows: Row[]) {
  const url = URL.createObjectURL(new Blob([csv(rows)], { type: 'text/csv' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: `${name}.csv` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Section({ name, about, rows, children }: { name: string; about?: string; rows?: Row[]; children: React.ReactNode }) {
  return (
    <section>
      <div className="flex items-end justify-between gap-3 border-b-[1.5px] border-ink pb-1.5">
        <h3 className={heading}>{name}</h3>
        {rows && <Button size="sm" variant="ghost" onClick={() => save(name.toLowerCase().replaceAll(' ', '-'), rows)}><Download size={13} /> CSV</Button>}
      </div>
      {about && <p className="pt-2 text-[12.5px] text-muted">{about}</p>}
      {children}
    </section>
  );
}

function Table({ rows, columns }: { rows: Row[]; columns?: string[] }) {
  const [all, setAll] = useState(false);
  const heads = columns ?? [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((h) => rows.some((r) => r[h] !== '' && r[h] !== null && typeof r[h] !== 'object'));
  const shown = all ? rows : rows.slice(0, 12);
  return (
    <div className="relative overflow-x-auto">
      <table className="num w-full text-left text-[13px]">
        <thead><tr>{heads.map((h) => <th key={h} className="py-2 pr-4 align-bottom text-[12px] font-semibold">{title(h)}</th>)}</tr></thead>
        <tbody>{shown.map((r, i) => <tr key={i} className="border-t border-line">{heads.map((h) => <td key={h} className="py-1.5 pr-4 whitespace-nowrap">{metricText(h, r[h])}</td>)}</tr>)}</tbody>
      </table>
      {rows.length > 12 && <Button size="sm" variant="ghost" className="mt-1" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${rows.length}`}</Button>}
    </div>
  );
}

/* The first three kinds of shift get the three solid colours; any more are outlined. Every cell also carries its letters. */
const FILLS = ['bg-pop text-pop-ink', 'bg-brand text-brand-ink', 'bg-ink text-paper'];

function Roster({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.assignments);
  // Benchmark instances number their days instead of dating them.
  const day = (r: Row) => String(r.date ?? r.day);
  const days = [...new Set(rows.map(day))].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }));
  const people = [...new Set(rows.map((r) => String(r.name)))].sort();
  const shifts = [...new Set(rows.map((r) => String(r.shift)))];
  const at = new Map(rows.map((r) => [`${r.name}|${day(r)}`, r]));
  const short = (s: string) => (shifts.filter((x) => x[0] === s[0]).length > 1 ? s.slice(0, 2) : s[0]);
  const fill = (s: string) => FILLS[shifts.indexOf(s)] ?? 'bg-surface';
  const date = (d: string) => (/^\d{4}-/.test(d) ? new Date(d + 'T00:00:00') : null);
  return (
    <Section name="Roster" rows={rows}>
      <ul className="flex flex-wrap gap-x-5 gap-y-1 py-2.5 text-[12.5px]">{shifts.map((s) => <li key={s} className="flex items-center gap-1.5"><span className={'grid size-5 place-items-center rounded-[3px] border border-ink text-[10.5px] font-semibold ' + fill(s)}>{short(s)}</span>{s}</li>)}</ul>
      <div className="relative overflow-x-auto pb-1">
        <table className="border-separate border-spacing-[2px] text-[12.5px]">
          <thead><tr><th className="sticky left-0 bg-paper"><span className="sr-only">Person</span></th>{days.map((d) => <th key={d} className={'min-w-7 text-center text-[11px] leading-tight font-medium ' + ([0, 6].includes(date(d)?.getDay() ?? -1) ? 'text-brand' : 'text-muted')}>{date(d)?.toLocaleDateString('en-GB', { weekday: 'narrow' })}<span className="num block">{date(d)?.getDate() ?? d}</span></th>)}<th className="pl-2 text-right text-[11px] font-medium text-muted">Shifts</th></tr></thead>
          <tbody>
            {people.map((p) => (
              <tr key={p}>
                <th scope="row" className="sticky left-0 bg-paper pr-3 text-left font-medium whitespace-nowrap">{p}</th>
                {days.map((d) => {
                  const r = at.get(`${p}|${d}`);
                  return <td key={d} title={r ? `${p}, ${d}: ${r.shift}${r.skill ? `, ${r.skill}` : ''}` : `${p}, ${d}: off`} className={'h-7 min-w-7 rounded-[3px] text-center text-[11px] font-semibold ' + (r ? 'border border-ink ' + fill(String(r.shift)) : 'bg-sunk')}>{r ? <><span aria-hidden>{short(String(r.shift))}</span><span className="sr-only">{String(r.shift)}</span></> : <span className="sr-only">off</span>}</td>;
                })}
                <td className="num pl-2 text-right">{days.filter((d) => at.has(`${p}|${d}`)).length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

/** One measure over a few settings, as labelled bars from zero. */
function Bars({ rows, label, value }: { rows: Row[]; label: (r: Row) => string; value: string }) {
  const top = Math.max(...rows.map((r) => Number(r[value]) || 0));
  return (
    <dl className="mt-3 space-y-1.5 text-[13px]">
      {rows.map((r) => (
        <div key={label(r)} className="grid grid-cols-[4rem_1fr_5rem] items-center gap-3" title={`${label(r)}: ${metricText(value, r[value])}`}>
          <dt className="num">{label(r)}</dt>
          <dd aria-hidden className="h-4 rounded-r-[4px] bg-brand" style={{ width: `${(100 * (Number(r[value]) || 0)) / (top || 1)}%` }} />
          <dd className="num text-right">{metricText(value, r[value])}</dd>
        </div>
      ))}
    </dl>
  );
}

function Stock({ solution }: { solution: Row }) {
  const policies = rowsOf(solution.policies);
  const now = policies.filter((p) => Number(p.order_now) > 0).sort((a, b) => Number(b.order_now) - Number(a.order_now));
  const rest = policies.filter((p) => !(Number(p.order_now) > 0));
  const trade = rowsOf(solution.trade_off);
  const late = rowsOf(solution.disruptions);
  const columns = ['sku', ...(policies.some((p) => p.location) ? ['location'] : []), 'order_now', 'reorder_point', 'order_up_to', 'weekly_forecast', 'expected_service'];
  return (
    <>
      <Section name="Order today" rows={policies} about={`${now.length} of ${policies.length} products are at or below their reorder point. The file holds all of them.`}>{now.length > 0 && <Table rows={now} columns={columns} />}</Section>
      {rest.length > 0 && <Section name="Leave for now"><Table rows={rest} columns={columns.filter((c) => c !== 'order_now')} /></Section>}
      <div className="grid gap-x-10 gap-y-9 md:grid-cols-2">
        {trade.length > 0 && <Section name="Cost of a higher target" about="Yearly cost of holding and ordering, by share of demand met from stock."><Bars rows={trade} label={(r) => metricText('service_level', r.service_level)} value="annual_cost" /></Section>}
        {late.length > 0 && <Section name="If a supplier is late" about="Share of demand met on last quarter's sales, with that supplier late."><Table rows={late} columns={['supplier', 'weeks_late', 'normally', 'service_level']} /></Section>}
      </div>
    </>
  );
}

function Findings({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.findings);
  const kinds = [...new Set(rows.map((r) => String(r.type)))];
  const [kind, setKind] = useState('');
  const shown = rows.filter((r) => !kind || r.type === kind);
  return (
    <Section name={rows.length === 1 ? 'One thing to look at' : `${rows.length} things to look at`} rows={rows}>
      {rows.length === 0 && <p className="py-3 text-[13.5px]">Every payment has its invoice, and nothing is overdue.</p>}
      {kinds.length > 1 && (
        <label className="flex items-center gap-2 pt-3 text-[12.5px]">Show
          <select value={kind} onChange={(e) => setKind(e.target.value)} className="h-8 rounded-[6px] border-[1.5px] border-ink bg-surface px-2"><option value="">everything</option>{kinds.map((k) => <option key={k} value={k}>{title(k).toLowerCase()} ({rows.filter((r) => r.type === k).length})</option>)}</select>
        </label>
      )}
      <ul>
        {shown.map((f, i) => (
          <li key={i} className="border-b border-line py-3 last:border-0">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
              <b className="font-semibold">{title(String(f.type))}{f.confidence !== 'certain' && <span className="ml-2 rounded-[4px] border border-ink bg-amber-wash px-1.5 text-[11.5px] font-medium text-amber">a person should decide</span>}</b>
              <span className="num serif text-[16px]">{String(f.amount)}</span>
            </div>
            <p className="mt-0.5 text-[13.5px]">{String(f.text)}</p>
            <ul className="mt-1.5 flex flex-wrap gap-1.5">
              {rowsOf(f.evidence).map((e, j) => <li key={j} className="rounded-[4px] border border-line-2 bg-surface px-1.5 py-0.5 font-mono text-[11px] text-ink-2">{String(e.file)}:{String(e.line)} {e.field ? `${e.field} = ` : ''}<b className="text-ink">{String(e.value)}</b></li>)}
            </ul>
          </li>
        ))}
      </ul>
    </Section>
  );
}

/** Every route on a plain map, one picked out in colour, with its timetable. */
function Routes({ solution }: { solution: Row }) {
  const routes = rowsOf(solution.routes);
  const visits = rowsOf(solution.visits);
  const left = Array.isArray(solution.left_out) ? solution.left_out.map(String) : [];
  const [picked, setPicked] = useState(String(routes[0].vehicle));
  const of = (name: string) => visits.filter((v) => v.vehicle === name);
  const depot = solution.depot as Row | undefined;
  const placed = depot && visits.every((v) => typeof v.lat === 'number' && typeof v.lon === 'number');
  const hm = (t: unknown) => String(t ?? '').slice(0, 5);

  // A degree of longitude is shorter than one of latitude, so it is scaled to keep shapes true.
  const flat = placed ? [depot, ...visits].map((p) => ({ x: Number(p.lon) * Math.cos((Number(depot.lat) * Math.PI) / 180), y: -Number(p.lat) })) : [];
  const [x0, y0] = [Math.min(...flat.map((p) => p.x)), Math.min(...flat.map((p) => p.y))];
  const [w, h] = [Math.max(...flat.map((p) => p.x)) - x0, Math.max(...flat.map((p) => p.y)) - y0];
  const scale = Math.min(640 / (w || 1e-9), 420 / (h || 1e-9));
  const at = flat.map((p) => [24 + (p.x - x0) * scale, 24 + (p.y - y0) * scale]);
  const spot = new Map(visits.map((v, i) => [v, at[i + 1]]));
  const line = (name: string) => [at[0], ...of(name).map((v) => spot.get(v)!), at[0]].map((p) => p.map((n) => n.toFixed(1)).join(',')).join(' ');
  const order = [...routes.filter((r) => r.vehicle !== picked), ...routes.filter((r) => r.vehicle === picked)].map((r) => String(r.vehicle));

  return (
    <Section name="Routes" rows={visits}>
      {left.length > 0 && <p className="mt-3 rounded-[6px] border-[1.5px] border-ink bg-amber-wash px-3 py-2 text-[13.5px]"><b>Left out:</b> {left.join(', ')}</p>}
      <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Vehicle">
        {routes.map((r) => {
          const on = r.vehicle === picked;
          return <button key={String(r.vehicle)} type="button" aria-pressed={on} onClick={() => setPicked(String(r.vehicle))} className={'rounded-[6px] border-[1.5px] border-ink px-3 py-1.5 text-left text-[13px] ' + (on ? 'bg-brand text-brand-ink' : 'bg-surface')}><b className="block font-semibold">{String(r.vehicle)}</b><span className="num text-[12px]">{r.leaves ? `${hm(r.leaves)} to ${hm(r.back)}, ` : ''}{String(r.stops)} stops</span></button>;
        })}
      </div>
      {placed && (
        <svg viewBox={`0 0 ${(w * scale + 48).toFixed(0)} ${(h * scale + 48).toFixed(0)}`} className="mt-3 max-h-[460px] w-full rounded-[8px] border-[1.5px] border-ink bg-surface" role="img" aria-label={`Map of ${routes.length} routes from the depot, with ${picked} picked out. The table below lists its stops.`}>
          {order.map((name) => {
            const on = name === picked;
            return (
              <g key={name} onClick={() => setPicked(name)} className="cursor-pointer">
                <polyline points={line(name)} fill="none" stroke="transparent" strokeWidth={14} />
                <polyline points={line(name)} fill="none" strokeLinejoin="round" className={on ? 'stroke-brand' : 'stroke-ink'} strokeWidth={on ? 3 : 1} strokeOpacity={on ? 1 : 0.45} />
                {of(name).map((v) => {
                  const [x, y] = spot.get(v)!;
                  return <g key={String(v.stop)}><title>{`${v.stop}, ${name}, ${hm(v.service_begins)}`}</title><circle cx={x} cy={y} r={on ? 9 : 4} className={on ? 'fill-brand stroke-ink' : 'fill-paper stroke-ink'} strokeWidth={1.5} />{on && <text x={x} y={y + 3.5} textAnchor="middle" className="num fill-brand-ink text-[10px] font-semibold">{String(v.order)}</text>}</g>;
                })}
              </g>
            );
          })}
          <g><title>Depot</title><rect x={at[0][0] - 9} y={at[0][1] - 9} width={18} height={18} rx={3} className="fill-pop stroke-ink" strokeWidth={1.5} /><text x={at[0][0]} y={at[0][1] + 3.5} textAnchor="middle" className="fill-pop-ink text-[10px] font-semibold">D</text></g>
        </svg>
      )}
      <Table key={picked} rows={of(picked).map((v) => ({ ...v, service_begins: hm(v.service_begins) }))} columns={['order', 'stop', ...(visits.some((v) => v.service_begins) ? ['service_begins'] : []), 'demand']} />
      <h4 className="mt-6 text-[13px] font-semibold">All vehicles</h4>
      <Table rows={routes.map((r) => ({ ...r, load: `${r.load} of ${r.capacity}`, ...(r.leaves ? { leaves: hm(r.leaves), back: hm(r.back) } : {}) }))} columns={['vehicle', 'stops', 'load', 'leaves', 'back', 'distance_km', 'cost'].filter((c) => routes.some((r) => c in r))} />
    </Section>
  );
}

export function SolutionView({ solver, solution }: { solver: string; solution: Row }) {
  if (solver === 'workforce-scheduler' && rowsOf(solution.assignments).length) return <Roster solution={solution} />;
  if (solver === 'inventory-optimizer' && rowsOf(solution.policies).length) return <Stock solution={solution} />;
  if (solver === 'vehicle-router' && rowsOf(solution.routes).length) return <Routes solution={solution} />;
  if (solver === 'document-audit' && Array.isArray(solution.findings)) return <Findings solution={solution} />;
  const plain = Object.entries(solution).filter(([, v]) => v === null || typeof v !== 'object');
  return (
    <>
      {plain.length > 0 && <Section name="Answer"><dl className="mt-2 space-y-1">{plain.map(([k, v]) => <div key={k} className="grid grid-cols-[12rem_1fr] gap-2"><dt className="text-muted">{title(k)}</dt><dd className="num font-semibold">{metricText(k, v)}</dd></div>)}</dl></Section>}
      {Object.entries(solution).filter(([, v]) => rowsOf(v).length > 0).map(([k, v]) => <Section key={k} name={title(k)} rows={rowsOf(v)}><Table rows={rowsOf(v)} /></Section>)}
    </>
  );
}
