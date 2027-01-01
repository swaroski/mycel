/** What each solver found, drawn the way its reader would lay it out. A solver this file does not know gets plain tables. */
import { Download } from 'lucide-react';
import { Fragment, useState } from 'react';
import { Button } from '../components/ui';
import { csv, metricText, title } from './solve';
import { Line, type Point } from './WhatIf';

type Row = Record<string, unknown>;
const heading = 'serif text-[18px]';
const rowsOf = (v: unknown): Row[] => (Array.isArray(v) && v.length > 0 && v.every((r) => r && typeof r === 'object' && !Array.isArray(r)) ? (v as Row[]) : []);

export function save(name: string, rows: Row[]) {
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

const WHEN = ['time', 'date', 'day', 'week', 'hour', 'month', 'quarter', 'year', 'period', 'step'];
const RANGE = ['low', 'high'];

/** Names and moments first, then numbers, then their range. The server sends columns by the alphabet. */
function inOrder(rows: Row[], declared: string[]): string[] {
  const heads = [...new Set(rows.flatMap((r) => Object.keys(r)))].filter((h) => rows.some((r) => r[h] !== '' && r[h] !== null && typeof r[h] !== 'object'));
  const rank = (h: string) => {
    if (declared.includes(h)) return declared.indexOf(h) / 1000;
    const v = rows.find((r) => r[h] !== null && r[h] !== '')?.[h];
    return WHEN.includes(h) ? 1 : typeof v === 'string' ? 2 : RANGE.includes(h) ? 4 : typeof v === 'number' ? 3 : 5;
  };
  return heads.sort((a, b) => rank(a) - rank(b));
}

/** A line for a table that runs over time, with one row for each moment, or for each moment and thing. */
function Course({ rows }: { rows: Row[] }) {
  const heads = Object.keys(rows[0]);
  const when = WHEN.find((h) => heads.includes(h));
  const [thing, setThing] = useState('');
  if (!when) return null;
  const at = (r: Row) => (typeof r[when] === 'number' ? (r[when] as number) : /^\d{4}-\d\d/.test(String(r[when])) ? Date.parse(String(r[when])) : NaN);
  const numbers = heads.filter((h) => h !== when && !RANGE.includes(h) && rows.every((r) => typeof r[h] === 'number' || r[h] === null) && rows.some((r) => typeof r[h] === 'number'));
  const things = heads.filter((h) => h !== when && new Set(rows.map((r) => r[h])).size * new Set(rows.map(at)).size === rows.length && rows.every((r) => typeof r[h] === 'string'));
  const moments = new Set(rows.map(at)).size;
  const by = moments === rows.length ? '' : things[0];
  if (by === undefined || moments < 5 || !numbers.length || rows.some((r) => Number.isNaN(at(r)))) return null;
  const names = by ? [...new Set(rows.map((r) => String(r[by])))] : [];
  const picked = names.includes(thing) ? thing : names[0];
  const main = heads.includes('low') && heads.includes('high') ? numbers.find((n) => ['value', 'forecast', 'expected'].includes(n)) ?? numbers[0] : '';
  const points: Point[] = rows.filter((r) => !by || String(r[by]) === picked).map((r) => ({
    label: String(r[when]), x: at(r), values: Object.fromEntries(numbers.filter((n) => typeof r[n] === 'number').map((n) => [n, r[n] as number])),
    ...(main && typeof r.low === 'number' && typeof r.high === 'number' ? { bands: { [main]: [r.low, r.high] as [number, number] } } : {}),
  })).sort((a, b) => a.x - b.x);
  return (
    <div className="mt-3">
      {names.length > 1 && <label className="mb-2 flex items-center gap-2 text-[13px]">{title(by)}: <select value={picked} onChange={(e) => setThing(e.target.value)} className="h-8 max-w-60 rounded-[6px] border-[1.5px] border-ink bg-surface px-2">{names.map((n) => <option key={n}>{n}</option>)}</select></label>}
      <Line measures={main ? [main, ...numbers.filter((n) => n !== main)] : numbers} name={title(when)} about="Over time" points={points} />
    </div>
  );
}

function Table({ rows, columns }: { rows: Row[]; columns?: string[] }) {
  const [all, setAll] = useState(false);
  const heads = columns ?? inOrder(rows, []);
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

/** What the roster asks of each person. Older records have no such list. */
function Hours({ solution }: { solution: Row }) {
  const people = rowsOf(solution.people);
  if (!people.length) return null;
  return (
    <Section name="Hours of each person" rows={people} about="Nights and weekends are counted together. The share is of the hours that each may work.">
      <Bars wide rows={people} label={(r) => String(r.name)} value="hours" />
      <Table rows={people.map((p) => ({ ...p, share_of_max: p.share_of_max === null ? '' : `${Math.round(Number(p.share_of_max) * 100)}%` }) as Row)} columns={['name', 'hours', 'share_of_max', 'nights_and_weekends']} />
    </Section>
  );
}

/** Which statements are proved, and the Lean file with the proofs. */
function Theorems({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.theorems);
  return (
    <>
      <Section name="Statements" rows={rows}>
        <ul>
          {rows.map((t) => (
            <li key={String(t.name)} className="border-b border-line py-2.5 last:border-0">
              <span className="font-mono text-[13px] font-semibold break-words">{String(t.name)}</span> <span className={'ml-1 ' + (t.proved ? 'rounded-[4px] border border-ink bg-pop px-1.5 text-[11.5px] font-medium text-pop-ink' : 'rounded-[4px] border border-ink px-1.5 text-[11.5px] font-medium')}>{t.proved ? 'proved' : 'still open'}</span>
              {t.method !== '' && <span className="mt-1 block font-mono text-[11.5px] break-words text-ink-2">{String(t.method)}</span>}
            </li>
          ))}
        </ul>
      </Section>
      <Section name="The Lean file"><pre className="mt-3 max-h-[28rem] overflow-auto rounded-[8px] border-[1.5px] border-ink bg-surface p-3 font-mono text-[11.5px] whitespace-pre-wrap">{String(solution.file)}</pre></Section>
    </>
  );
}

/** One measure over a few settings, as labelled bars from zero. */
function Bars({ rows, label, value, wide }: { rows: Row[]; label: (r: Row) => string; value: string; wide?: boolean }) {
  const top = Math.max(...rows.map((r) => Number(r[value]) || 0));
  return (
    <dl className="mt-3 space-y-1.5 text-[13px]">
      {rows.map((r) => (
        <div key={label(r)} className={'grid items-center gap-3 ' + (wide ? 'grid-cols-[8rem_1fr_5rem]' : 'grid-cols-[4rem_1fr_5rem]')} title={`${label(r)}: ${metricText(value, r[value])}`}>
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

/** The plan as bars over working days. Violet bars cannot start later unless something else moves too. */
function Timeline({ solution }: { solution: Row }) {
  const tasks = rowsOf(solution.tasks);
  const last = Math.max(...tasks.map((t) => Number(t.last_day)));
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => last / s <= 12) ?? 1000;
  const marks = Array.from({ length: Math.floor(last / step) }, (_, i) => (i + 1) * step);
  const slack = tasks.some((t) => 'can_slip_days' in t);
  const at = (day: number) => `${(100 * day) / last}%`;
  const when = (t: Row) => (t.starts ? `${t.starts} to ${t.ends}` : `day ${t.first_day} to ${t.last_day}`);
  const simulated = rowsOf(solution.simulated);
  const overruns = rowsOf(solution.overruns);
  return (
    <>
      <Section name="Timeline" rows={tasks}>
        {slack && (
          <ul className="flex flex-wrap gap-x-5 gap-y-1 py-2.5 text-[12.5px]">
            <li className="flex items-center gap-1.5"><span aria-hidden className="h-3.5 w-6 rounded-[3px] border border-ink bg-brand" />No room to move</li>
            <li className="flex items-center gap-1.5"><span aria-hidden className="h-3.5 w-6 rounded-[3px] border border-ink bg-pop" />Can start later</li>
            <li className="flex items-center gap-1.5"><span aria-hidden className="h-0 w-6 border-t-2 border-dashed border-ink-2" />By this much</li>
          </ul>
        )}
        <div className="relative overflow-x-auto pb-1">
          <div className="min-w-[640px]">
            <div className="grid grid-cols-[11rem_1fr] text-[11px] text-muted"><span>Working day</span><div aria-hidden className="relative h-5">{marks.map((m) => <span key={m} className="num absolute -translate-x-full pr-1" style={{ left: at(m) }}>{m}</span>)}</div></div>
            <ol>
              {tasks.map((t) => {
                const [first, days, slip] = [Number(t.first_day) - 1, Number(t.days), Number(t.can_slip_days ?? 0)];
                return (
                  <li key={String(t.task)} className="grid grid-cols-[11rem_1fr] items-center border-t border-line text-[12.5px]" title={`${t.task}: ${when(t)}${slip ? `, can start ${slip} days later` : ''}`}>
                    <span className="truncate py-1 pr-3">{String(t.task)}<span className="sr-only">, {when(t)}{slack && (slip ? `, can start ${slip} days later` : ', no room to move')}</span></span>
                    <div aria-hidden className="relative h-6">
                      {marks.map((m) => <span key={m} className="absolute inset-y-0 border-l border-line" style={{ left: at(m) }} />)}
                      {slip > 0 && <span className="absolute top-1/2 border-t-2 border-dashed border-ink-2" style={{ left: at(first + days), width: at(slip) }} />}
                      <span className={'absolute inset-y-1 rounded-[3px] border border-ink ' + (slack && !slip ? 'bg-brand' : 'bg-pop')} style={{ left: at(first), width: days ? at(days) : '3px' }} />
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        </div>
      </Section>
      {simulated.length > 0 && <Section name="If tasks run early or late" about="Share of simulated runs that finish by each working day, and that cost no more than each sum."><Table rows={simulated.map((r) => ({ share_of_runs: metricText('share', r.chance), done_by_day: r.finish_days, costs_up_to: r.cost }))} /></Section>}
      {overruns.length > 0 && <Section name="What can overrun" rows={overruns} about="What each task adds if it alone takes its longest."><Table rows={overruns} columns={['task', 'extra_days', 'later_finish_days', 'extra_cost']} /></Section>}
      <Section name="Tasks"><Table rows={tasks} columns={['task', 'starts', 'ends', 'first_day', 'last_day', 'days', 'supplier', 'amount', 'can_slip_days'].filter((c) => tasks.some((t) => c in t && t[c] !== '') && !(c.endsWith('_day') && tasks[0].starts))} /></Section>
    </>
  );
}

const quoted = (v: unknown) => (v === '' ? <i className="text-muted">empty</i> : <span className="font-mono text-[12.5px] break-all">{String(v)}</span>);

function Repairs({ solution }: { solution: Row }) {
  const repairs = rowsOf(solution.repairs);
  const [column, setColumn] = useState('');
  const [all, setAll] = useState(false);
  const columns = [...new Set(repairs.map((r) => String(r.column)))];
  const wanted = repairs.filter((r) => !column || r.column === column);
  const cleaned = rowsOf(solution.cleaned);
  const more = [['Left for a person', 'flags'], ['Repeated rows', 'duplicates'], ['Changed since the earlier table', 'changes_since_earlier'], ['Columns', 'columns']] as const;
  return (
    <>
      <Section name="Repairs" rows={repairs} about="Row numbers are the ones a spreadsheet shows. The file holds every old value, so each repair can be undone.">
        <div className="flex flex-wrap items-center gap-3 pt-3 text-[12.5px]">
          {columns.length > 1 && <label className="flex items-center gap-2">Column <select value={column} onChange={(e) => setColumn(e.target.value)} className="h-8 rounded-[6px] border-[1.5px] border-ink bg-surface px-2"><option value="">all of them</option>{columns.map((c) => <option key={c} value={c}>{c} ({repairs.filter((r) => r.column === c).length})</option>)}</select></label>}
          {cleaned.length > 0 && <Button size="sm" variant="outline" onClick={() => save('repaired-table', cleaned)}><Download size={13} /> Repaired table</Button>}
        </div>
        {repairs.length === 0 && <p className="py-3 text-[13.5px]">Nothing needed a repair.</p>}
        <ul>
          {(all ? wanted : wanted.slice(0, 20)).map((r) => (
            <li key={`${r.row}|${r.column}`} className="grid gap-x-4 border-b border-line py-2 text-[13px] last:border-0 sm:grid-cols-[9rem_1fr]">
              <span className="text-muted"><span className="num">Row {String(r.row)}</span>, {String(r.column)}</span>
              <div><p><del className="no-underline"><span className="sr-only">was </span>{quoted(r.before)}</del> <span aria-hidden>→</span><span className="sr-only"> becomes </span> <ins className="rounded-[3px] bg-pop px-1 font-semibold text-pop-ink no-underline">{quoted(r.after)}</ins>{r.confidence === 'uncertain' && <span className="ml-2 rounded-[4px] border border-ink bg-amber-wash px-1.5 text-[11.5px] font-medium text-amber">a person should decide</span>}</p><p className="text-[12px] text-muted">{String(r.reason)}</p></div>
            </li>
          ))}
        </ul>
        {wanted.length > 20 && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${wanted.length}`}</Button>}
      </Section>
      {more.map(([name, key]) => rowsOf(solution[key]).length > 0 && <Section key={key} name={name} rows={rowsOf(solution[key])}><Table rows={rowsOf(solution[key])} /></Section>)}
    </>
  );
}

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function Energy({ solution }: { solution: Row }) {
  const week = rowsOf(solution.typical_week);
  const use = new Map(week.map((w) => [`${w.day}|${w.hour}`, Number(w.kwh)]));
  const top = Math.max(...use.values());
  const options = rowsOf(solution.options);
  const unusual = rowsOf(solution.unusual);
  const ahead = solution.forecast as Row | null | undefined;
  return (
    <>
      <Section name="Tariffs" about="A year of the present use under each."><Bars wide rows={rowsOf(solution.tariffs)} label={(r) => String(r.tariff)} value="yearly_cost" /></Section>
      {options.length > 0 && <Section name="Measures" rows={options}><Table rows={options.map((o) => ({ ...o, chosen: o.chosen ? 'yes' : '' }))} columns={['measure', 'chosen', 'cost', 'saves_alone_per_year', 'payback_years']} /></Section>}
      <Section name="A typical week" about={`Average use for each hour. The darkest cell is ${metricText('kwh', top)} kWh.`} rows={week}>
        <div className="relative overflow-x-auto pt-3 pb-1">
          <table className="w-full min-w-[560px] table-fixed border-separate border-spacing-[2px] text-[11px]">
            <thead><tr><th className="w-10"><span className="sr-only">Day</span></th>{Array.from({ length: 24 }, (_, h) => <th key={h} className="num font-medium text-muted">{h % 3 ? <span className="sr-only">{h}</span> : h}</th>)}</tr></thead>
            <tbody>{WEEKDAYS.map((d, i) => <tr key={d}><th scope="row" className="pr-2 text-left font-medium">{d}</th>{Array.from({ length: 24 }, (_, h) => { const k = use.get(`${i}|${h}`); return <td key={h} title={k === undefined ? `${d} ${h}:00, no readings` : `${d} ${h}:00, ${metricText('kwh', k)} kWh`} className="h-6 rounded-[3px] border border-line bg-surface p-0"><span className="block h-full rounded-[2px] bg-brand" style={{ opacity: k === undefined ? 0 : Math.max(0.04, k / top) }} /><span className="sr-only">{k === undefined ? 'none' : metricText('kwh', k)}</span></td>; })}</tr>)}</tbody>
          </table>
        </div>
      </Section>
      {unusual.length > 0 && <Section name="More than normal" rows={unusual} about="The costliest first. Each may have a good reason, so ask before you act."><Table rows={unusual} /></Section>}
      {ahead && (
        <Section name="The days ahead" rows={rowsOf(ahead.days)} about={`Taken from ${ahead.method}. ${ahead.error === null ? '' : `On the last ${rowsOf(ahead.tested).length} days, which it had not seen, it was ${Math.round(Number(ahead.error) * 100)}% off a day. `}Four of five days should fall between low and high.`}>
          <Table rows={rowsOf(ahead.days).map((d) => ({ day: new Date(String(d.from).replace(' ', 'T')).toLocaleDateString('en', { weekday: 'short', day: 'numeric', month: 'short' }), kwh: d.kwh, low: d.low, high: d.high, cost: d.cost }) as Row)} />
        </Section>
      )}
    </>
  );
}

/** One class, teacher or room at a time, as the grid that hangs on its door. */
function Timetable({ solution }: { solution: Row }) {
  const lessons = rowsOf(solution.lessons);
  const by = { class: 'Class', teacher: 'Teacher', room: 'Room' } as const;
  const names = (l: Row, k: string) => (k === 'class' ? String(l.class ?? '').split('; ') : [String(l[k])]).filter(Boolean);
  const all = (k: string) => [...new Set(lessons.flatMap((l) => names(l, k)))].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }));
  const kinds = (Object.keys(by) as (keyof typeof by)[]).filter((k) => all(k).length > 0);
  const [kind, setKind] = useState<keyof typeof by>(kinds[0]);
  const [name, setName] = useState(all(kinds[0])[0]);
  // The rows are in the order of the week, so the first of each day gives the order of the days.
  const days = [...new Set(lessons.map((l) => String(l.day)))];
  const periods = lessons.map((l) => Number(l.period));
  const rows = Array.from({ length: Math.max(...periods) - Math.min(...periods) + 1 }, (_, i) => Math.min(...periods) + i);
  const mine = lessons.filter((l) => names(l, kind).includes(name));
  const pick = 'h-8 rounded-[6px] border-[1.5px] border-ink bg-surface px-2';
  return (
    <Section name="Timetable" rows={lessons} about="The file holds every lesson of the week.">
      <div className="flex flex-wrap gap-4 py-3 text-[12.5px]">
        <label className="flex items-center gap-2">For a <select value={kind} onChange={(e) => { const k = e.target.value as keyof typeof by; setKind(k); setName(all(k)[0]); }} className={pick}>{kinds.map((k) => <option key={k} value={k}>{by[k].toLowerCase()}</option>)}</select></label>
        <label className="flex items-center gap-2">{by[kind]} <select value={name} onChange={(e) => setName(e.target.value)} className={pick}>{all(kind).map((n) => <option key={n}>{n}</option>)}</select></label>
      </div>
      <div className="relative overflow-x-auto pb-1">
        <table className="w-full min-w-[620px] table-fixed border-separate border-spacing-[3px] text-[12.5px]">
          <caption className="sr-only">Week of {name}</caption>
          <thead><tr><th className="w-8"><span className="sr-only">Period</span></th>{days.map((d) => <th key={d} className="pb-1 text-left text-[12px] font-semibold">{d}</th>)}</tr></thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p}>
                <th scope="row" className="num text-left font-medium text-muted">{p}</th>
                {days.map((d) => {
                  const l = mine.find((x) => x.day === d && Number(x.period) === p);
                  return <td key={d} className={'h-14 rounded-[4px] border p-1.5 align-top ' + (l ? 'border-ink bg-surface' : 'border-line bg-sunk')}>{l ? <><b className="block truncate font-semibold">{String(l.subject)}</b><span className="block truncate text-[11.5px] text-muted">{[kind !== 'class' && l.class, kind !== 'teacher' && l.teacher, kind !== 'room' && l.room].filter(Boolean).join(', ')}</span></> : <span className="sr-only">free</span>}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

const wash = 'rounded-[4px] border border-ink bg-amber-wash px-1.5 text-[11.5px] font-medium text-amber';

function Suspects({ solution }: { solution: Row }) {
  const suspects = rowsOf(solution.suspects);
  const chart = solution.chart as { service: string; metric: string; points: { minute: number; value: number }[] } | null;
  const lines = rowsOf(solution.new_lines);
  const slow = rowsOf(solution.slow_steps);
  const top = Math.max(...suspects.map((s) => Number(s.score)), 1e-9);
  const [w, h] = [640, 190];
  const minutes = chart?.points.map((p) => p.minute) ?? [];
  const values = chart?.points.map((p) => p.value) ?? [];
  const [x0, x1, y1] = [Math.min(...minutes), Math.max(...minutes), Math.max(...values, 1e-9)];
  const x = (m: number) => 8 + ((m - x0) / (x1 - x0 || 1)) * (w - 16);
  const y = (v: number) => h - 26 - (v / y1) * (h - 50);
  return (
    <>
      <Section name="Where to look first" rows={suspects.map((s) => ({ service: s.service, score: s.score }))} about="Longer bars stand for services that changed more when the incident began.">
        <ol className="mt-2">
          {suspects.map((s, i) => {
            const signals = rowsOf(s.signals).filter((m) => Number(m.times_usual) >= 1);
            const crash = s.crash as Row | null;
            const failing = s.failing as Row | null | undefined;
            return (
              <li key={String(s.service)} className="border-b border-line py-2.5 last:border-0">
                <div className="grid grid-cols-[8.5rem_1fr_3rem] items-center gap-3">
                  <span className={i ? 'truncate' : 'serif truncate text-[18px]'}>{String(s.service)}</span>
                  <span aria-hidden className={'h-4 rounded-r-[4px] ' + (i ? 'bg-ink/30' : 'bg-brand')} style={{ width: `${Math.max(0, 100 * Number(s.score)) / top}%` }} />
                  <span className="num text-right">{metricText('score', s.score)}</span>
                </div>
                {i < 3 && (signals.length > 0 || crash || failing || rowsOf(s.code).length > 0) && (
                  <ul className="mt-1 space-y-0.5 text-[12.5px] text-ink-2">
                    {signals.map((m) => <li key={String(m.metric)}>{title(String(m.metric))} went from <span className="num">{metricText('v', m.before)}</span> to <span className="num">{metricText('v', m.after)}</span></li>)}
                    {failing && <li><span className="num">{metricText('n', failing.after)}</span> of <span className="num">{metricText('n', failing.after_of)}</span> calls that {String(failing.caller)} recorded as {String(failing.operation)} failed since the start, <span className="num">{metricText('n', failing.before)}</span> of <span className="num">{metricText('n', failing.before_of)}</span> before</li>}
                    {rowsOf(s.code).map((c) => <li key={String(c.text)}><span className="num">{metricText('n', c.after)}</span> stack traces since the start end in <code className="font-mono text-[11.5px] break-all">{String(c.file)}:{String(c.line)}</code>{c.name ? ` (${String(c.name)})` : ''}, <span className="num">{metricText('n', c.before)}</span> before</li>)}
                    {crash && <li><pre className="mt-1 max-h-28 overflow-auto rounded-[4px] border border-line bg-sunk p-2 font-mono text-[11.5px] whitespace-pre-wrap">{String(crash.text)}</pre>{String(crash.after)} times since the start, {String(crash.before)} before</li>}
                  </ul>
                )}
              </li>
            );
          })}
        </ol>
      </Section>
      {slow.length > 0 && (
        <Section name="Slowest steps" rows={slow} about="What each step takes by itself in milliseconds, without the calls it waits for.">
          <Table rows={slow.map((r) => ({ step: `${r.operation} of ${r.service}`, before: r.own_ms_before ?? '', since_the_start: r.own_ms_after, calls: r.calls_after, share_of_all_time: metricText('share', r.share) }))} />
        </Section>
      )}
      {chart && chart.points.length > 1 && (
        <Section name={`${title(chart.metric)} of ${chart.service}`} rows={chart.points as unknown as Row[]} about="The signal that moved most, by minutes from the start of the incident.">
          <svg viewBox={`0 0 ${w} ${h}`} className="mt-3 w-full rounded-[8px] border-[1.5px] border-ink bg-surface" role="img" aria-label={`${title(chart.metric)} of ${chart.service} over time. It is at most ${metricText('v', y1)}. The file holds the values.`}>
            <rect x={x(0)} y={0} width={w - x(0)} height={h} className="fill-lilac-wash" />
            <line x1={8} x2={w - 8} y1={y(0)} y2={y(0)} className="stroke-line-2" />
            <line x1={x(0)} x2={x(0)} y1={0} y2={h} className="stroke-ink" strokeWidth={1.5} strokeDasharray="4 3" />
            <text x={x(0) + 6} y={14} className="fill-ink text-[11px] font-semibold">Start</text>
            <polyline points={chart.points.map((p) => `${x(p.minute).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ')} fill="none" strokeLinejoin="round" strokeWidth={2} className="stroke-brand" />
            {chart.points.map((p) => <circle key={p.minute} cx={x(p.minute)} cy={y(p.value)} r={7} fill="transparent"><title>{`${metricText('m', p.minute)} min: ${metricText('v', p.value)}`}</title></circle>)}
            <text x={8} y={h - 8} className="num fill-muted text-[11px]">{Math.round(x0)} min</text>
            <text x={w - 8} y={h - 8} textAnchor="end" className="num fill-muted text-[11px]">{Math.round(x1)} min</text>
            <text x={8} y={14} className="num fill-muted text-[11px]">{metricText('v', y1)}</text>
          </svg>
        </Section>
      )}
      {lines.length > 0 && <Section name="New in the logs" rows={lines} about="Lines that did not appear before the start. Numbers are left out as #."><ul>{lines.map((l, i) => <li key={i} className="flex gap-3 border-b border-line py-2 text-[12.5px] last:border-0"><b className="w-24 shrink-0 truncate font-semibold">{String(l.service)}</b><span className="min-w-0 grow font-mono text-[11.5px] break-words">{String(l.text).split('\n')[0]}</span><span className="num shrink-0">{String(l.count)}</span></li>)}</ul></Section>}
    </>
  );
}

/** Each difference with its interval, on one scale per outcome. */
function Comparisons({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.comparisons);
  const outcomes = [...new Set(rows.map((r) => String(r.outcome)))];
  const pooled = solution.pooled as Row | undefined;
  return (
    <>
      <Section name="Differences" rows={rows} about="The dot is the difference and the line is its interval. A line across the middle mark can be chance.">
        {outcomes.map((o) => {
          const mine = rows.filter((r) => r.outcome === o);
          const far = Math.max(...mine.flatMap((r) => [Math.abs(Number(r.low)), Math.abs(Number(r.high))]), 1e-12);
          const at = (v: unknown) => 50 + (48 * Number(v)) / far;
          return (
            <div key={o} className="border-b border-line py-3 last:border-0">
              <h4 className="serif text-[16px]">{title(o)}</h4>
              <ul className="mt-1">
                {mine.map((r) => {
                  const real = r.answer === 'higher' || r.answer === 'lower';
                  return (
                    <li key={`${r.group}|${r.control}`} className="grid grid-cols-[1fr_auto] items-center gap-x-3 py-1 text-[13px] sm:grid-cols-[10rem_1fr_11rem]" title={`${metricText('v', r.difference)}, between ${metricText('v', r.low)} and ${metricText('v', r.high)}`}>
                      <span className="truncate">{String(r.group)} <span className="text-muted">against {String(r.control)}</span></span>
                      <svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden className="order-last col-span-2 h-5 w-full sm:order-none sm:col-span-1">
                        <line x1={50} x2={50} y1={0} y2={10} vectorEffect="non-scaling-stroke" className="stroke-ink" strokeWidth={1} />
                        <line x1={at(r.low)} x2={at(r.high)} y1={5} y2={5} vectorEffect="non-scaling-stroke" className={real ? 'stroke-brand' : 'stroke-muted'} strokeWidth={3} />
                        <line x1={at(r.difference)} x2={at(r.difference)} y1={5} y2={5} vectorEffect="non-scaling-stroke" strokeLinecap="round" className={real ? 'stroke-brand' : 'stroke-muted'} strokeWidth={11} />
                      </svg>
                      <span className={'num text-right ' + (real ? 'font-semibold' : 'text-muted')}>{Number(r.difference) > 0 ? '+' : ''}{metricText('v', r.difference)}, {String(r.answer)}</span>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </Section>
      {pooled && <Section name="With the earlier studies" rows={rowsOf(solution.studies)} about={`Together they give ${metricText('v', pooled.difference)}, between ${metricText('v', pooled.low)} and ${metricText('v', pooled.high)}.`}><Table rows={rowsOf(solution.studies)} /></Section>}
      <Section name="Averages" rows={rowsOf(solution.groups)}><Table rows={rowsOf(solution.groups)} /></Section>
    </>
  );
}

function Sites({ solution }: { solution: Row }) {
  const open = rowsOf(solution.open);
  const places = rowsOf(solution.places);
  const map = solution.map as { places: [number, number][]; sites: { site: string; at: [number, number]; open: boolean; new: boolean }[] };
  const scenarios = rowsOf(solution.scenarios);
  const groups = rowsOf(solution.groups);
  const unit = String(solution.unit ?? 'km');
  const all = [...(map?.places ?? []), ...(map?.sites ?? []).map((s) => s.at)];
  // Positions on the globe get their true shape. Plain x and y are left as they are.
  const globe = all.every(([x, y]) => Math.abs(x) <= 180 && Math.abs(y) <= 90);
  const squeeze = globe && all.length ? Math.cos((all[0][1] * Math.PI) / 180) : 1;
  const [x0, x1] = [Math.min(...all.map((p) => p[0])) * squeeze, Math.max(...all.map((p) => p[0])) * squeeze];
  const [y0, y1] = [Math.min(...all.map((p) => p[1])), Math.max(...all.map((p) => p[1]))];
  const scale = Math.min(640 / (x1 - x0 || 1e-9), 460 / (y1 - y0 || 1e-9));
  const at = ([x, y]: [number, number]) => [28 + (x * squeeze - x0) * scale, 28 + (y1 - y) * scale];
  const site = new Map(map?.sites.map((s) => [s.site, at(s.at)]));
  const most = Math.max(...places.map((p) => Number(p.people)), 1);
  return (
    <>
      <Section name="Open sites" rows={places} about="The file holds every place with its nearest site.">
        {all.length > 0 && (
          <>
            <svg viewBox={`0 0 ${((x1 - x0) * scale + 56).toFixed(0)} ${((y1 - y0) * scale + 56).toFixed(0)}`} className="mt-3 max-h-[500px] w-full rounded-[8px] border-[1.5px] border-ink bg-surface" role="img" aria-label={`Map of ${places.length} places, each joined to the nearest of ${open.length} open sites. The tables below hold the same.`}>
              {places.map((p, i) => { const [a, b] = at(map.places[i]); const s = site.get(String(p.site)); return s && <line key={i} x1={a} y1={b} x2={s[0]} y2={s[1]} className="stroke-ink" strokeOpacity={0.3} />; })}
              {places.map((p, i) => { const [a, b] = at(map.places[i]); return <circle key={i} cx={a} cy={b} r={3 + 9 * Math.sqrt(Number(p.people) / most)} className="fill-lilac-wash stroke-ink" strokeWidth={1}><title>{`${p.place}, ${metricText('n', p.people)} people, ${metricText('d', p.distance)} ${unit} to ${p.site}`}</title></circle>; })}
              {map.sites.filter((s) => !s.open).map((s) => { const [a, b] = at(s.at); return <rect key={s.site} x={a - 4} y={b - 4} width={8} height={8} className="fill-surface stroke-ink" strokeWidth={1}><title>{`${s.site}, not chosen`}</title></rect>; })}
              {map.sites.filter((s) => s.open).map((s) => { const [a, b] = at(s.at); const end = a > (x1 - x0) * scale - 50; return <g key={s.site}><title>{`${s.site}, ${s.new ? 'to be opened' : 'open today'}`}</title><rect x={a - 8} y={b - 8} width={16} height={16} rx={3} className={(s.new ? 'fill-brand' : 'fill-pop') + ' stroke-ink'} strokeWidth={1.5} /><text x={end ? a - 12 : a + 12} y={b + 4} textAnchor={end ? 'end' : 'start'} className="fill-ink stroke-surface text-[12px] font-semibold" strokeWidth={3} paintOrder="stroke">{s.site}</text></g>; })}
            </svg>
            <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px]">
              <li className="flex items-center gap-1.5"><span className="size-3.5 rounded-[3px] border border-ink bg-brand" />to be opened</li>
              {map.sites.some((s) => s.open && !s.new) && <li className="flex items-center gap-1.5"><span className="size-3.5 rounded-[3px] border border-ink bg-pop" />open today</li>}
              <li className="flex items-center gap-1.5"><span className="size-2.5 border border-ink bg-surface" />not chosen</li>
              <li className="flex items-center gap-1.5"><span className="size-3 rounded-full border border-ink bg-lilac-wash" />place, larger with more people</li>
            </ul>
          </>
        )}
        <Table rows={open} columns={['site', 'new', 'people', ...(open.some((s) => Number(s.cost)) ? ['cost'] : [])]} />
      </Section>
      <div className="grid gap-x-10 gap-y-9 md:grid-cols-2">
        {scenarios.length > 1 && <Section name="With less and with more" rows={scenarios} about={`The average way in ${unit}, by ${scenarios[0].kind === 'budget' ? 'budget' : 'number of open sites'}.`}><Bars wide rows={scenarios} label={(r) => metricText('n', r.limit)} value="average_distance" /></Section>}
        {groups.length > 0 && <Section name="Who it serves" rows={groups} about={`The average and the longest way of each group in ${unit}.`}><Table rows={groups} columns={['group', 'people', 'average', 'farthest']} /></Section>}
      </div>
    </>
  );
}

function Roads({ solution }: { solution: Row }) {
  const roads = rowsOf(solution.roads).map((r) => ({ ...r, road: `${r.from} to ${r.to}`, of_capacity: `${Math.round(Number(r.full) * 100)}%` }) as Row).sort((a, b) => Number(b.hours_lost) - Number(a.hours_lost));
  const works = rowsOf(solution.works).map((w) => ({ ...w, road: `${w.from} to ${w.to}` }) as Row);
  const slow = roads.filter((r) => Number(r.hours_lost) > 0);
  const driven = rowsOf(solution.simulation);
  return (
    <>
      <Section name="Where time is lost" about="Hours lost by all drivers together, on the roads that cost them the most.">
        {slow.length === 0 ? <p className="py-3 text-[13.5px]">No road holds anyone up.</p> : <Bars wide rows={slow.slice(0, 10)} label={(r) => String(r.road)} value="hours_lost" />}
      </Section>
      {works.length > 0 && <Section name="Works" rows={rowsOf(solution.works)} about="Hours that each would save by itself. A minus sign means it would cost drivers time."><Table rows={works} columns={['road', 'cost', 'saves_hours', 'chosen']} /></Section>}
      {driven.map((d) => (
        <Section key={String(d.case)} name={`Driven one by one, ${d.case}`} rows={rowsOf(d.queues)} about={`${metricText('trips', d.trips)} vehicles take ${metricText('hours', d.vehicle_hours)} hours, ${metricText('hours', d.hours_queueing)} of them in queues. The last one arrives after ${metricText('minutes', d.minutes_until_clear)} minutes. These are the worst queues.`}>
          <Bars wide rows={rowsOf(d.queues).slice(0, 6)} label={(r) => `${r.from} to ${r.to}`} value="longest" />
        </Section>
      ))}
      <Section name="All roads" rows={rowsOf(solution.roads)}><Table rows={roads} columns={['road', 'flow', 'of_capacity', 'minutes', 'hours_lost', 'widened']} /></Section>
    </>
  );
}

/** Which warehouse supplies whom, and what one failure would mean. */
function Distribution({ solution }: { solution: Row }) {
  const open = rowsOf(solution.open).map((w) => ({ ...w, use: `${Math.round(Number(w.use) * 100)}%` }) as Row);
  const failures = rowsOf(solution.failures).map((f) => ({ if_this_fails: f.warehouse, units_missing: f.units_missing, short: (f.customers_short as string[]).join(', ') || 'nobody', extra_shipping: f.extra_cost ?? '' }) as Row);
  return (
    <>
      <Section name="Warehouses to run" rows={rowsOf(solution.open)}><Bars wide rows={rowsOf(solution.open)} label={(r) => String(r.warehouse)} value="shipped" /><Table rows={open} columns={['warehouse', 'shipped', 'capacity', 'use', 'running_cost']} /></Section>
      <Section name="If one fails" rows={failures} about="The best that the other open warehouses can do on their own."><Table rows={failures} /></Section>
      <Section name="Shipments" rows={rowsOf(solution.shipments)}><Table rows={rowsOf(solution.shipments)} columns={['warehouse', 'customer', 'units', 'cost']} /></Section>
    </>
  );
}

function Architecture({ solution }: { solution: Row }) {
  const cuts = rowsOf(solution.cuts), wrong = rowsOf(solution.violations), circles = rowsOf(solution.circles);
  return (
    <>
      <Section name="Uses to remove" rows={cuts} about="The cheapest set that leaves no circle. A person decides whether each one makes sense.">
        {cuts.length ? <Table rows={cuts} columns={['module', 'uses', 'count', 'where']} /> : <p className="py-3 text-[13.5px]">There is no circle, so nothing has to go.</p>}
      </Section>
      {circles.length > 0 && <Section name="Modules in circles">{circles.map((c) => <p key={String(c.circle)} className="border-b border-line py-2 font-mono text-[12px] break-words last:border-0">{(c.modules as string[]).join(', ')}</p>)}</Section>}
      {wrong.length > 0 && <Section name="Against the layers" rows={wrong}><Table rows={wrong} columns={['module', 'uses', 'where']} /></Section>}
      <Section name="What a change can reach" rows={rowsOf(solution.modules)} about="Affects counts every module that uses this one, directly or through others."><Table rows={rowsOf(solution.modules)} columns={['module', 'affects', 'used_by', 'uses']} /></Section>
    </>
  );
}

const WENT_WRONG: Record<string, string> = { going_in_circles: 'Going in circles', unknown_tool: 'Tool does not exist', missing_argument: 'Argument left out', same_error_again: 'Same error again', ended_on_an_error: 'Ended on an error', expected_tool_not_used: 'Expected tool not used' };

/** Relationships found on half of the rows, with how they did on the other half. */
function Hypotheses({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.hypotheses);
  const width = (v: unknown) => `${Math.min(100, Math.abs(Number(v)) * 100)}%`;
  return (
    <Section name="Hypotheses" rows={rows} about="Strength runs from 0, no link, to 1, or to -1 where one is lower. Each was found on one half of the rows and tested on the other.">
      <ul>
        {rows.map((h) => (
          <li key={String(h.hypothesis)} className="grid gap-x-6 gap-y-2 border-b border-line py-3 last:border-0 sm:grid-cols-[1fr_15rem]">
            <div className="min-w-0">
              <p className="text-[14.5px] break-words">{String(h.hypothesis).replaceAll('_', ' ')}</p>
              <p className="mt-1 text-[12.5px] text-muted"><b className={'mr-2 font-semibold ' + (h.answer === 'confirmed' ? 'text-brand' : 'text-ink-2')}>{h.answer === 'confirmed' ? 'Confirmed' : 'Not confirmed'}</b>Chance alone gives one as strong in {Number(h.p_corrected) < 0.0001 ? 'fewer than 1 in 10,000 cases' : `${(Number(h.p_corrected) * 100).toFixed(1)}% of cases`}.</p>
              {rowsOf(h.explained_by).length > 0 && <p className="mt-1 text-[12.5px]">Most of it goes away with {rowsOf(h.explained_by).map((e) => String(e.column).replaceAll('_', ' ')).join(' or ')} accounted for.</p>}
            </div>
            <dl className="num grid grid-cols-[3.2rem_1fr_2.6rem] items-center gap-x-2 gap-y-1 text-[12px]">
              {([['found', h.strength_found, 'bg-lilac-wash'], ['tested', h.strength_tested, 'bg-brand']] as const).map(([name, v, fill]) => (
                <Fragment key={name}><dt className="text-muted">{name}</dt><dd aria-hidden className="h-3"><span className={'block h-full min-w-px border border-ink ' + fill} style={{ width: width(v) }} /></dd><dd className="text-right">{Number(v).toFixed(2)}</dd></Fragment>
              ))}
            </dl>
          </li>
        ))}
      </ul>
      {rows.length === 0 && <p className="py-3 text-[13.5px]">No pair of columns showed a pattern worth testing.</p>}
    </Section>
  );
}

function AgentProblems({ solution }: { solution: Row }) {
  const problems = rowsOf(solution.problems).map((p) => ({ run: p.run, problem: WENT_WRONG[String(p.problem)] ?? title(String(p.problem)), tool: p.tool, what_happened: p.detail, lines: (p.lines as number[]).slice(0, 6).join(', ') }) as Row);
  const signs = rowsOf(solution.signs).map((s) => ({ problem: WENT_WRONG[String(s.sign)] ?? title(String(s.sign)), failed_runs: `${s.failed_with} of ${s.failed_runs}`, passed_runs: `${s.passed_with} of ${s.passed_runs}`, chance: Number(s.p_adjusted) < 0.001 ? 'under 0.001' : Number(s.p_adjusted).toFixed(3) }) as Row);
  return (
    <>
      <Section name="What went wrong" rows={problems}>{problems.length ? <Table rows={problems} /> : <p className="py-3 text-[13.5px]">None of the rules found anything.</p>}</Section>
      {signs.length > 0 && <Section name="Does it go with failing?" rows={signs} about="How likely a split at least this uneven would be by chance, corrected for looking at several problems."><Table rows={signs} /></Section>}
      <Section name="Tools" rows={rowsOf(solution.tools)}><Table rows={rowsOf(solution.tools).map((t) => ({ ...t, failure_rate: `${Math.round(Number(t.failure_rate) * 100)}%` }) as Row)} /></Section>
    </>
  );
}

const ASKED: Record<string, string> = { over_cost: 'Over cost', late: 'Late', contracts_over_project: 'Contracts over the project', split: 'Under the tender limit in parts', repeated: 'Entered twice', one_bid: 'One bid', one_supplier: 'Mostly one supplier' };

function Questions({ solution }: { solution: Row }) {
  const rows = rowsOf(solution.questions);
  const counts = solution.counts as Record<string, number>;
  const [kind, setKind] = useState('');
  const [all, setAll] = useState(false);
  const found = rows.filter((r) => !kind || r.kind === kind);
  const from = (r: Row, what: string) => (Array.isArray(r[what]) && (r[what] as number[]).length ? `${what === 'contract_lines' ? 'contracts' : 'projects'} line ${(r[what] as number[]).slice(0, 8).join(', ')}${(r[what] as number[]).length > 8 ? ' and more' : ''}` : '');
  return (
    <>
      <Section name="Worth a question" rows={rows.map((r) => ({ kind: r.kind, who: r.who, amount: r.amount, detail: r.detail, contract_lines: String(r.contract_lines), project_lines: String(r.project_lines) }))} about="Each can have an ordinary reason. None shows that anyone did something wrong.">
        {rows.length === 0 && <p className="py-3 text-[13.5px]">None of the rules found anything.</p>}
        {Object.keys(counts).length > 1 && <label className="flex items-center gap-2 pt-3 text-[12.5px]">Show<select value={kind} onChange={(e) => setKind(e.target.value)} className="h-8 rounded-[6px] border-[1.5px] border-ink bg-surface px-2"><option value="">everything</option>{Object.entries(counts).map(([k, n]) => <option key={k} value={k}>{(ASKED[k] ?? title(k)).toLowerCase()} ({n})</option>)}</select></label>}
        <ul>
          {found.slice(0, all ? undefined : 12).map((q, i) => (
            <li key={i} className="border-b border-line py-3 last:border-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="font-semibold">{String(q.who)} <span className={'ml-1 ' + wash}>{ASKED[String(q.kind)] ?? title(String(q.kind))}</span></b>{Number(q.amount) > 0 && <span className="num serif text-[16px]">{metricText('amount', q.amount)}</span>}</div>
              <p className="mt-0.5 text-[13.5px]">{String(q.detail).replace(/^./, (c) => c.toUpperCase())}.</p>
              <p className="mt-1 font-mono text-[11.5px] text-muted">{[from(q, 'project_lines'), from(q, 'contract_lines')].filter(Boolean).join('; ')}</p>
            </li>
          ))}
        </ul>
        {found.length > 12 && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${found.length}`}</Button>}
      </Section>
      {rowsOf(solution.buyers).length > 0 && <Section name="Spent by each buyer" rows={rowsOf(solution.buyers)}><Table rows={rowsOf(solution.buyers)} /></Section>}
    </>
  );
}

/** One line per day, with the days that cost more shaded. */
const EFFECTS: Record<string, string> = { worse: 'for the worse', better: 'for the better', unknown: 'good or bad is not known' };

function Figures({ solution }: { solution: Row }) {
  const changes = rowsOf(solution.changes), limits = rowsOf(solution.limits), gaps = rowsOf(solution.gaps);
  const called = (r: Row) => [r.metric, r.group].filter(Boolean).join(', ');
  const chart = (solution.chart ?? []) as { metric: string; group: string; start: string; values: number[] }[];
  const day = (start: string, i: number) => new Date(Date.parse(start) + i * 86_400_000).toISOString().slice(0, 10);
  return (
    <>
      <Section name="What changed suddenly" rows={changes.map((r) => Object.fromEntries(Object.entries(r).filter(([k]) => !['compared_with', 'change_size'].includes(k))))} about="Each is compared with the same weekdays in the weeks before it.">
        {changes.length === 0 && <p className="py-3 text-[13.5px]">No figure changed suddenly.</p>}
        <ul>
          {changes.slice(0, 30).map((r) => (
            <li key={`${called(r)}|${r.from}`} className="border-b border-line py-3 last:border-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="font-semibold">{called(r)} {String(r.direction)} <span className={'ml-1 ' + wash}>{r.over ? 'over' : 'still lasts'}</span></b>{r.change != null && <span className="num serif text-[16px]">{Number(r.change) > 0 ? '+' : ''}{Math.round(Number(r.change) * 100)}%</span>}</div>
              <p className="mt-0.5 text-[13.5px]"><span className="num">{metricText('v', r.before)}</span> a day before, <span className="num">{metricText('v', r.after)}</span> {r.over ? `from ${r.from} to ${r.to}` : `since ${r.from}`}, {EFFECTS[String(r.effect)]}{r.money ? <>. Worth <span className="num">{metricText('v', r.money)}</span> so far</> : ''}.</p>
            </li>
          ))}
        </ul>
      </Section>
      {limits.length > 0 && <Section name="Limits" rows={limits}><Table rows={limits.map((r) => ({ figure: called(r), state: r.state === 'near' ? 'will be broken' : 'broken', limit: `${r.side === 'low' ? 'at least' : 'at most'} ${r.limit}`, now: r.value, day: r.day }))} /></Section>}
      {chart.length > 0 && <Section name="Day by day" about="The shaded days are the changes. Each figure has a scale of its own.">{chart.map((c) => <Daily key={called(c as unknown as Row)} service={called(c as unknown as Row)} what="Value" points={c.values.map((cost, i) => ({ day: day(c.start, i), cost }))} rises={changes.filter((r) => r.metric === c.metric && r.group === c.group)} />)}</Section>}
      {gaps.length > 0 && <Section name="Days without a value" rows={gaps}><Table rows={gaps} /></Section>}
    </>
  );
}

function Daily({ service, points, rises, what = 'Cost' }: { what?: string; service: string; points: { day: string; cost: number }[]; rises: Row[] }) {
  const [w, h] = [640, 150];
  const top = Math.max(...points.map((p) => p.cost), 1e-9);
  const x = (i: number) => 8 + (i / Math.max(1, points.length - 1)) * (w - 16);
  const y = (v: number) => h - 24 - (v / top) * (h - 46);
  const at = (day: unknown) => points.findIndex((p) => p.day === day);
  return (
    <figure className="mt-3">
      <figcaption className="text-[13px] font-semibold">{service}</figcaption>
      <svg viewBox={`0 0 ${w} ${h}`} className="mt-1 w-full rounded-[8px] border-[1.5px] border-ink bg-surface" role="img" aria-label={`${what} of ${service} by day, at most ${metricText('v', top)}. The list above has the numbers.`}>
        {rises.map((r) => <rect key={String(r.from)} x={x(Math.max(0, at(r.from) - 0.5))} width={Math.max(4, x(at(r.to) + 0.5) - x(at(r.from) - 0.5))} y={0} height={h} className="fill-lilac-wash" />)}
        <line x1={8} x2={w - 8} y1={y(0)} y2={y(0)} className="stroke-line-2" />
        <polyline points={points.map((p, i) => `${x(i).toFixed(1)},${y(p.cost).toFixed(1)}`).join(' ')} fill="none" strokeLinejoin="round" strokeWidth={2} className="stroke-brand" />
        {points.map((p, i) => <rect key={p.day} x={x(i) - 4} y={0} width={8} height={h} fill="transparent"><title>{`${p.day}: ${metricText('v', p.cost)}`}</title></rect>)}
        <text x={8} y={h - 8} className="num fill-muted text-[11px]">{points[0].day}</text>
        <text x={w - 8} y={h - 8} textAnchor="end" className="num fill-muted text-[11px]">{points[points.length - 1].day}</text>
        <text x={8} y={14} className="num fill-muted text-[11px]">{metricText('v', top)}</text>
      </svg>
    </figure>
  );
}

function Bill({ solution }: { solution: Row }) {
  const rises = rowsOf(solution.rises);
  const chart = rowsOf(solution.chart) as unknown as { service: string; points: { day: string; cost: number }[] }[];
  const unit = solution.currency ? ` ${solution.currency}` : '';
  return (
    <>
      <Section name="What began to cost more" rows={rises.map((r) => ({ service: r.service, from: r.from, to: r.to, over: r.over, before_per_day: r.before_per_day, after_per_day: r.after_per_day, extra: r.extra }))} about="Each is compared with the same weekdays in the weeks before it.">
        {rises.length === 0 && <p className="py-3 text-[13.5px]">No service had a sudden rise.</p>}
        <ul>
          {rises.slice(0, 20).map((r) => (
            <li key={`${r.service}|${r.from}`} className="border-b border-line py-3 last:border-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="font-semibold">{String(r.service)} <span className={'ml-1 ' + wash}>{r.over ? 'over' : 'still lasts'}</span></b><span className="num serif text-[16px]">+{metricText('v', r.extra)}{unit}</span></div>
              <p className="mt-0.5 text-[13.5px]"><span className="num">{metricText('v', r.before_per_day)}</span> a day before, <span className="num">{metricText('v', r.after_per_day)}</span> {r.over && r.from !== r.to ? `from ${r.from} to ${r.to}` : r.over ? `on ${r.from}` : `since ${r.from}`}.</p>
              {rowsOf(r.parts).filter((p) => Number(p.share) >= 0.5).map((p) => <p key={String(p.kind)} className="mt-0.5 text-[12.5px] text-ink-2"><span className="num">{Math.round(Math.min(1, Number(p.share)) * 100)}%</span> of it is in {title(String(p.kind)).toLowerCase()} <span className="font-mono text-[11.5px] break-all">{String(p.name)}</span></p>)}
            </li>
          ))}
        </ul>
      </Section>
      {chart.length > 0 && <Section name="Cost by day" about="The shaded days are the rises. Each service has a scale of its own.">{chart.map((c) => <Daily key={c.service} service={c.service} points={c.points} rises={rises.filter((r) => r.service === c.service)} />)}</Section>}
      <Section name="Every service" rows={rowsOf(solution.services)}><Table rows={rowsOf(solution.services)} /></Section>
    </>
  );
}

/** A diff as text: added and removed lines keep their sign, so colour is not the only mark. */
function Diff({ text }: { text: string }) {
  return (
    <pre className="mt-3 overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface py-2 font-mono text-[12px]" tabIndex={0} aria-label="The change as a diff">
      {text.split('\n').filter(Boolean).map((l, i) => <span key={i} className={'block w-max min-w-full px-3 ' + (/^(\+\+\+|---|@@)/.test(l) ? 'text-muted' : l.startsWith('+') ? 'bg-pop text-pop-ink' : l.startsWith('-') ? 'bg-lilac-wash line-through' : '')}>{l}</span>)}
    </pre>
  );
}

function Fix({ solution }: { solution: Row }) {
  const [others, failing, suspects] = [rowsOf(solution.others), rowsOf(solution.failing), rowsOf(solution.suspects)];
  return (
    <>
      {solution.diff ? <Section name="The change" about="Nothing was changed in your files. Read it before you use it."><Diff text={String(solution.diff)} /></Section> : <Section name="The change"><p className="py-3 text-[13.5px]">No small edit makes the tests pass. The lines below are where to look.</p></Section>}
      {others.length > 0 && <Section name="Others that pass the same tests" about="The tests do not tell these apart from the one above."><div>{others.map((o, i) => <details key={i} className="border-b border-line py-2 text-[13px] last:border-0"><summary className="cursor-pointer">{String(o.file)} line {String(o.line)}: {String(o.what)}</summary><Diff text={String(o.diff)} /></details>)}</div></Section>}
      <Section name="Tests that failed" rows={failing}><ul>{failing.map((f) => <li key={String(f.test)} className="border-b border-line py-2 last:border-0"><b className="font-mono text-[12px] font-semibold break-all">{String(f.test)}</b><p className="font-mono text-[11.5px] break-words text-muted">{String(f.why).split('\n')[0]}</p></li>)}</ul></Section>
      {suspects.length > 0 && <Section name="Lines the failing tests point to" rows={suspects}><ul>{suspects.map((s) => <li key={`${s.file}:${s.line}`} className="grid grid-cols-[1fr_3rem] gap-3 border-b border-line py-1.5 font-mono text-[11.5px] last:border-0"><span className="min-w-0 break-words"><span className="text-muted">{String(s.file)}:{String(s.line)}</span> {String(s.text)}</span><span className="num text-right">{metricText('v', s.score)}</span></li>)}</ul></Section>}
    </>
  );
}

function Papers({ solution }: { solution: Row }) {
  const [rows, unread, earlier, closest] = [rowsOf(solution.studies), rowsOf(solution.unread), rowsOf(solution.earlier), rowsOf(solution.closest).slice(0, 5)];
  const kinds = [...new Set(rows.map((r) => String(r.kind)))];
  const [all, setAll] = useState(false);
  const link = (doi: unknown) => (/^10\.\d+\/\S+$/.test(String(doi)) ? `https://doi.org/${encodeURI(String(doi))}` : undefined);
  const source = (r: Row) => (link(r.doi) ? <a href={link(r.doi)} target="_blank" rel="noreferrer" className="underline">{String(r.study)}</a> : String(r.study));
  return (
    <>
      {rows.length === 0 && <p className="text-[13.5px]">No abstract gives an effect with an interval.</p>}
      {kinds.map((k) => {
        const mine = rows.filter((r) => r.kind === k);
        const log = Boolean(mine[0].on_log_scale);
        const on = (v: unknown) => (log ? Math.log(Number(v)) : Number(v));
        // The middle half of the widths sets the scale, so that one wide study does not flatten the rest.
        const ends = mine.map((r) => Math.max(Math.abs(on(r.low)), Math.abs(on(r.high)))).sort((a, b) => a - b);
        const far = Math.max(ends[Math.floor(0.75 * (ends.length - 1))] * 1.2, 1e-12);
        const at = (v: unknown) => Math.max(0, Math.min(100, 50 + (50 * on(v)) / far));
        return (
          <Section key={k} name={title(k)} rows={mine} about="The dot is the effect and the line is its interval. The mark in the middle stands for no effect.">
            <ul>
              {mine.slice(0, all ? undefined : 15).map((r, i) => (
                <li key={i} className="border-b border-line py-2 text-[13px] last:border-0">
                  <div className="grid grid-cols-[1fr_auto] items-center gap-x-3 sm:grid-cols-[9rem_1fr_11rem]">
                    <span className="truncate">{source(r)}</span>
                    <svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden className="order-last col-span-2 h-5 w-full sm:order-none sm:col-span-1">
                      <line x1={50} x2={50} y1={0} y2={10} vectorEffect="non-scaling-stroke" className="stroke-ink" strokeWidth={1} />
                      <line x1={at(r.low)} x2={at(r.high)} y1={5} y2={5} vectorEffect="non-scaling-stroke" className={r.side ? 'stroke-brand' : 'stroke-muted'} strokeWidth={3} />
                      <line x1={at(r.value)} x2={at(r.value)} y1={5} y2={5} vectorEffect="non-scaling-stroke" strokeLinecap="round" className={r.side ? 'stroke-brand' : 'stroke-muted'} strokeWidth={11} />
                    </svg>
                    <span className="num text-right">{metricText('v', r.value)} ({metricText('v', r.low)} to {metricText('v', r.high)})</span>
                  </div>
                  <p className="mt-1 text-[12.5px] text-ink-2">{String(r.sentence)}</p>
                </li>
              ))}
            </ul>
            {mine.length > 15 && <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>{all ? 'Show fewer' : `Show all ${mine.length}`}</Button>}
          </Section>
        );
      })}
      {earlier.length > 0 && <Section name="To pool" rows={earlier} about="Save this file and compare every row with its paper. Then write your name in the column checked, and give the file to the experiment analyst as earlier studies."><Table rows={earlier} columns={['study', 'difference', 'standard_error', 'doi']} /></Section>}
      {rowsOf(solution.map).length > 0 && (
        <Section name="What has been studied" rows={rowsOf(solution.map)} about="Papers that mention each group together with each outcome. A row with none may be a gap in the research, or in the search.">
          <Table rows={rowsOf(solution.map)} columns={['group', 'outcome', 'papers', 'with_an_effect']} />
        </Section>
      )}
      {closest.length > 0 && (
        <Section name="Closest to your question" about="By the words they share with it, the rare ones counting most.">
          <ol className="list-decimal py-2 pl-5 text-[13px]">{closest.map((p) => <li key={String(p.doi)} className="py-1">{String(p.title)} <span className="text-muted">{source(p)}</span></li>)}</ol>
        </Section>
      )}
      {unread.length > 0 && <Section name="Could not be read for certain" rows={unread}><details className="py-2 text-[13px]"><summary className="cursor-pointer">{unread.length === 1 ? 'One sentence' : `${unread.length} sentences`} with an interval</summary><ul>{unread.map((u, i) => <li key={i} className="border-b border-line py-2 last:border-0"><b className="font-semibold">{source(u)}</b> {String(u.sentence)}</li>)}</ul></details></Section>}
    </>
  );
}

/** A flow: what every step found, one step at a time. The last one is what was asked for. */
function FlowSteps({ solution }: { solution: Row }) {
  const steps = rowsOf(solution.steps);
  const [open, setOpen] = useState(steps.length - 1);
  const step = steps[open];
  return (
    <>
      <ol className="flex flex-wrap items-stretch gap-2" aria-label="Steps">
        {steps.map((s, i) => (
          <li key={String(s.name)} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden className="h-[2px] w-4 bg-ink" />}
            <button type="button" aria-pressed={i === open} onClick={() => setOpen(i)} className={'rounded-[6px] border-[1.5px] border-ink px-3 py-1.5 text-left text-[13px] ' + (i === open ? 'bg-brand text-brand-ink' : 'bg-surface')}><b className="block font-semibold">{i + 1}. {title(String(s.name))}</b><span className="text-[12px]">{title(String(s.solver))}</span></button>
          </li>
        ))}
      </ol>
      <p className="text-[14.5px]">{String(step.summary)}</p>
      <SolutionView key={open} solver={String(step.solver)} solution={step.solution as Row} />
    </>
  );
}

export function SolutionView({ solver, solution, outputs = {} }: { solver: string; solution: Row; outputs?: Record<string, { description: string; columns: string[] }> }) {
  if (solver === 'workforce-scheduler' && rowsOf(solution.assignments).length) return <><Roster solution={solution} /><Hours solution={solution} /></>;
  if (solver === 'theorem-prover' && Array.isArray(solution.theorems)) return <Theorems solution={solution} />;
  if (solver === 'inventory-optimizer' && rowsOf(solution.policies).length) return <Stock solution={solution} />;
  if (solver === 'vehicle-router' && rowsOf(solution.routes).length) return <Routes solution={solution} />;
  if (solver === 'document-audit' && Array.isArray(solution.findings)) return <Findings solution={solution} />;
  if (solver === 'project-planner' && rowsOf(solution.tasks).length) return <Timeline solution={solution} />;
  if (solver === 'data-quality' && Array.isArray(solution.repairs)) return <Repairs solution={solution} />;
  if (solver === 'energy-saver' && rowsOf(solution.typical_week).length) return <Energy solution={solution} />;
  if (solver === 'timetable-planner' && rowsOf(solution.lessons).length) return <Timetable solution={solution} />;
  if (solver === 'incident-finder' && rowsOf(solution.suspects).length) return <Suspects solution={solution} />;
  if (solver === 'experiment-analyst' && rowsOf(solution.comparisons).length) return <Comparisons solution={solution} />;
  if (solver === 'site-planner' && rowsOf(solution.open).length) return <Sites solution={solution} />;
  if (solver === 'traffic-planner' && rowsOf(solution.roads).length) return <Roads solution={solution} />;
  if (solver === 'distribution-planner' && rowsOf(solution.shipments).length) return <Distribution solution={solution} />;
  if (solver === 'architecture-review' && Array.isArray(solution.cuts)) return <Architecture solution={solution} />;
  if (solver === 'hypothesis-finder' && Array.isArray(solution.hypotheses)) return <Hypotheses solution={solution} />;
  if (solver === 'agent-review' && Array.isArray(solution.problems)) return <AgentProblems solution={solution} />;
  if (solver === 'spending-review' && Array.isArray(solution.questions)) return <Questions solution={solution} />;
  if (solver === 'metric-watch' && Array.isArray(solution.changes)) return <Figures solution={solution} />;
  if (solver === 'cloud-costs' && Array.isArray(solution.rises)) return <Bill solution={solution} />;
  if (solver === 'code-repair' && Array.isArray(solution.failing)) return <Fix solution={solution} />;
  if (solver === 'literature-finder' && Array.isArray(solution.studies)) return <Papers solution={solution} />;
  if (rowsOf(solution.steps).length && rowsOf(solution.steps).every((s) => s.solver && s.solution)) return <FlowSteps solution={solution} />;
  const plain = Object.entries(solution).filter(([, v]) => v === null || typeof v !== 'object');
  const told = Object.keys(outputs);
  const place = (k: string) => (told.includes(k) ? told.indexOf(k) : told.length);
  const tables = Object.entries(solution).filter(([, v]) => rowsOf(v).length > 0).sort(([a], [b]) => place(a) - place(b));
  return (
    <>
      {plain.length > 0 && <Section name="Answer"><dl className="mt-2 space-y-1">{plain.map(([k, v]) => <div key={k} className="grid grid-cols-[12rem_1fr] gap-2"><dt className="text-muted">{title(k)}</dt><dd className="num font-semibold">{metricText(k, v)}</dd></div>)}</dl></Section>}
      {tables.map(([k, v]) => <Section key={k} name={title(k)} about={outputs[k]?.description.replaceAll('`', '')} rows={rowsOf(v)}><Course rows={rowsOf(v)} /><Table rows={rowsOf(v)} columns={inOrder(rowsOf(v), outputs[k]?.columns ?? [])} /></Section>)}
    </>
  );
}
