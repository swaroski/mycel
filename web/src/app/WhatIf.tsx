/** Changes the facts behind a finished solve, and shows what the answer and the plan would become. */
import { Dices, ListOrdered, Plus, SlidersHorizontal, Trash2, TrendingUp } from 'lucide-react';
import { useState } from 'react';
import { Button } from '../components/ui';
import { solveFacts, whatIf, type Facts, type Scenario } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { Remote } from './Pages';
import { input } from './SolveFields';
import { metricText, title, VERDICTS } from './solve';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
/** `what` is a limit's name, `table.column`, or `table without column`. */
type Change = { what: string; percent: number; column: string; value: string };
type Found = { kind: 'try' | 'chance' | 'curve' | 'most'; metrics: Record<string, number>; scenarios: Scenario[]; sent: number };
const TRIALS = 40;
/** Numbers that say where or which, so that 10% more of them means nothing. */
const PLACES = /^(lat|lon|latitude|longitude|x|y|id|line|year|time)$|_(lat|lon|id)$/;
const STEPS = [-50, -40, -30, -20, -10, 0, 10, 20, 30, 40, 50];

const factor = (percent: number) => String(Math.round(100 + percent) / 100);
const signed = (percent: number) => (percent > 0 ? '+' : percent < 0 ? '\u2212' : '') + Math.abs(percent) + '%';
const only = (c: Change) => (c.column && c.value ? ` where ${c.column} = ${c.value}` : '');
const text = (c: Change) => (c.what.includes(' without ') ? `${c.what} = ${c.value}` : `${c.what} * ${factor(c.percent)}${c.what.includes('.') ? only(c) : ''}`);
const said = (c: Change) => (c.what.includes(' without ') ? `${c.value} is gone` : `${title(c.what.replace('.', ', '))} ${signed(c.percent)}${c.what.includes('.') && c.value ? ` for ${c.value}` : ''}`);

export function WhatIf({ id }: { id: string }) {
  const facts = useRemote(() => solveFacts(id), 0, id);
  return (
    <section id="what-if" className="scroll-mt-4">
      <h3 className={heading}>What if</h3>
      <div className="mt-3"><Remote r={facts} label="Reading what can be changed">{(f) => <Bench id={id} facts={f} />}</Remote></div>
    </section>
  );
}

function Bench({ id, facts }: { id: string; facts: Facts }) {
  const names = Object.entries(facts.tables).flatMap(([role, t]) => Object.keys(t.names).map((c) => ({ role, column: c })));
  const start: Change = { what: facts.limits[0]?.name ?? Object.entries(facts.tables).flatMap(([role, t]) => t.numbers.map((c) => `${role}.${c}`))[0] ?? '', percent: 10, column: '', value: '' };
  const [changes, setChanges] = useState<Change[]>([start]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [found, setFound] = useState<Found | null>(null);
  if (!start.what) return <p className="text-[13px] text-muted">This problem has no limits and no CSV tables with numbers, so there is nothing to change here.</p>;
  const patch = (i: number, next: Partial<Change>) => setChanges(changes.map((c, k) => (k === i ? { ...c, ...next } : c)));
  const ready = changes.filter((c) => (c.what.includes(' without ') ? c.value : c.percent !== 0));
  const shaken = ready.filter((c) => c.what && !c.what.includes(' without '));
  const limit = facts.limits.find((l) => l.name === changes[0]?.what);

  async function run(kind: Found['kind'], scenarios: Record<string, string[]>) {
    setBusy(kind);
    setError('');
    try {
      const r = await whatIf(id, scenarios);
      // A server sorts them by name. The curve needs them in the order of the limit.
      const order = Object.keys(scenarios);
      setFound({ kind, metrics: r.metrics, scenarios: r.scenarios.sort((a, b) => order.indexOf(a.name) - order.indexOf(b.name)), sent: order.length });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setBusy('');
  }
  const together = () => run('try', { ...(ready.length > 1 ? { 'All of them': ready.map(text) } : {}), ...Object.fromEntries(ready.map((c) => [said(c), [text(c)]])) });
  const chance = () => run('chance', Object.fromEntries(Array.from({ length: TRIALS }, (_, i) => [`Trial ${i + 1}`, shaken.map((c) => (c.what.includes('.') ? `${c.what} ~ ${Math.abs(c.percent)}%${only(c)}` : `${c.what} ~ ${Math.abs(c.percent)}%`))])));
  const curve = () => run('curve', Object.fromEntries(STEPS.map((p) => [(limit!.value * (100 + p) / 100).toLocaleString('en-US', { maximumFractionDigits: 3 }), [`${limit!.name} * ${factor(p)}`]])));

  // Limits first, then as many columns as two minutes are likely to be enough for.
  const all = [...facts.limits.map((l) => l.name), ...Object.entries(facts.tables).flatMap(([role, t]) => t.numbers.filter((c) => !PLACES.test(c)).map((c) => `${role}.${c}`))].slice(0, 16);
  const most = () => run('most', Object.fromEntries(all.flatMap((what) => [-10, 10].map((percent) => { const c = { ...start, what, percent }; return [said(c), [text(c)]]; }))));

  return (
    <div>
      <ul className="space-y-3">
        {changes.map((c, i) => {
          const [role, rest] = c.what.includes(' without ') ? c.what.split(' without ') : c.what.split('.');
          const gone = c.what.includes(' without ');
          const table = facts.tables[role];
          return (
            <li key={i} className="flex flex-wrap items-end gap-x-4 gap-y-2 rounded-[8px] border-[1.5px] border-ink bg-surface p-3">
              <label className="min-w-0 text-[12.5px] font-semibold">What changes
                <select value={c.what} onChange={(e) => patch(i, { what: e.target.value, column: '', value: '' })} className={input + ' mt-1 block max-w-60 font-normal'}>
                  {facts.limits.length > 0 && <optgroup label="Limits">{facts.limits.map((l) => <option key={l.name} value={l.name}>{title(l.name)}</option>)}</optgroup>}
                  {Object.entries(facts.tables).filter(([, t]) => t.numbers.length).map(([r, t]) => <optgroup key={r} label={title(r)}>{t.numbers.map((n) => <option key={n} value={`${r}.${n}`}>{title(n)}</option>)}</optgroup>)}
                  {names.length > 0 && <optgroup label="Take away">{names.map((n) => <option key={n.role + n.column} value={`${n.role} without ${n.column}`}>{title(n.role)} by {title(n.column).toLowerCase()}</option>)}</optgroup>}
                </select>
              </label>
              {gone ? (
                <label className="min-w-0 text-[12.5px] font-semibold">Which
                  <select value={c.value} onChange={(e) => patch(i, { value: e.target.value })} className={input + ' mt-1 block max-w-60 font-normal'}><option value="">choose one</option>{table?.names[rest]?.map((v) => <option key={v}>{v}</option>)}</select>
                </label>
              ) : (
                <label className="min-w-44 grow text-[12.5px] font-semibold"><span className="flex justify-between">By how much <output className="num font-mono">{signed(c.percent)}</output></span>
                  <input type="range" min={-90} max={100} step={5} value={c.percent} onChange={(e) => patch(i, { percent: Number(e.target.value) })} aria-valuetext={signed(c.percent)} className="mt-2.5 mb-2 block w-full accent-brand" />
                </label>
              )}
              {!gone && table && Object.keys(table.names).length > 0 && (
                <label className="min-w-0 text-[12.5px] font-semibold">Only for
                  <select value={c.column && JSON.stringify([c.column, c.value])} onChange={(e) => { const [column, value] = e.target.value ? JSON.parse(e.target.value) as string[] : ['', '']; patch(i, { column, value }); }} className={input + ' mt-1 block max-w-48 font-normal'}>
                    <option value="">every row</option>
                    {Object.entries(table.names).map(([column, values]) => <optgroup key={column} label={title(column)}>{values.map((v) => <option key={v} value={JSON.stringify([column, v])}>{v}</option>)}</optgroup>)}
                  </select>
                </label>
              )}
              {changes.length > 1 && <button type="button" onClick={() => setChanges(changes.filter((_, k) => k !== i))} aria-label={`Remove the change of ${title(c.what)}`} className="pb-2 text-muted hover:text-ember"><Trash2 size={16} /></button>}
            </li>
          );
        })}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!!busy || !ready.length} onClick={together}><SlidersHorizontal size={13} /> {busy === 'try' ? 'Solving' : 'Solve with this'}</Button>
        <Button size="sm" variant="outline" disabled={!!busy || !shaken.length} onClick={chance}><Dices size={13} /> {busy === 'chance' ? 'Solving up to 2 minutes' : `Try ${TRIALS} random versions`}</Button>
        {limit && <Button size="sm" variant="outline" disabled={!!busy} onClick={curve}><TrendingUp size={13} /> {busy === 'curve' ? 'Solving up to 2 minutes' : `Draw what ${title(limit.name).toLowerCase()} buys`}</Button>}
        {all.length > 1 && <Button size="sm" variant="outline" disabled={!!busy} onClick={most}><ListOrdered size={13} /> {busy === 'most' ? 'Solving up to 2 minutes' : 'Find what matters most'}</Button>}
        {changes.length < 6 && <Button size="sm" variant="quiet" onClick={() => setChanges([...changes, start])}><Plus size={13} /> Another change</Button>}
      </div>
      {error && <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
      <div role="status" className="mt-4">
        {found && found.scenarios.length < found.sent && <p className="mb-2 text-[12.5px] text-muted">Time ran out after {found.scenarios.length} of {found.sent}.</p>}
        {found && (found.kind === 'chance' ? <Chances found={found} /> : <>{found.kind === 'curve' && <Curve found={found} name={title(changes[0].what)} />}{found.kind === 'most' && <Most found={found} />}<Rows found={found} /></>)}
      </div>
    </div>
  );
}

const measured = (found: Found) => Object.keys(found.metrics).filter((k) => found.scenarios.some((s) => s.change[k]));
const plan = (s: Scenario) => (s.holds === null ? 'Not known' : s.holds ? 'Still works' : 'Breaks');

function Rows({ found }: { found: Found }) {
  const measures = measured(found);
  const best = found.scenarios.every((s) => !measures.some((k) => s.change[k])) && found.scenarios.every((s) => s.status === 'solved');
  return (
    <>
      {best && <p className="text-[13.5px]">The best answer comes to the same numbers.</p>}
      <div className="relative overflow-x-auto">
        <table className="num w-full text-left text-[13px]">
          <thead><tr>{['If', 'Best answer then', 'The plan you have', ...measures.map(title)].map((h) => <th key={h} className="py-2 pr-4 align-bottom text-[12px] font-semibold">{h}</th>)}</tr></thead>
          <tbody>{found.scenarios.map((s) => (
            <tr key={s.name} className="border-t border-line align-top">
              <th scope="row" className="py-1.5 pr-4 font-medium">{s.name}</th>
              <td className="py-1.5 pr-4 whitespace-nowrap">{VERDICTS[s.status]?.short ?? s.status}{s.time_limited && ', ran out of time'}</td>
              <td className={'py-1.5 pr-4 whitespace-nowrap ' + (s.holds === false ? 'font-semibold text-ember' : '')}>{plan(s)}</td>
              {measures.map((k) => <td key={k} className="py-1.5 pr-4 whitespace-nowrap">{k in s.metrics ? metricText(k, s.metrics[k]) : ''}{!!s.change[k] && <span className="block text-[11.5px] text-muted">{s.change[k] > 0 ? '+' : '\u2212'}{metricText(k, Math.abs(s.change[k]))}</span>}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </div>
      {found.scenarios.some((s) => s.breaks.length > 0 || s.status !== 'solved') && (
        <ul className="mt-3 space-y-1.5 text-[13px]">{found.scenarios.filter((s) => s.breaks.length > 0 || s.status !== 'solved').map((s) => <li key={s.name} className="border-l-4 border-brand pl-3"><b className="font-semibold">{s.name}.</b> {s.status !== 'solved' && s.summary} {s.breaks.length > 0 && <>Your plan would break this: {s.breaks.join('; ')}</>}</li>)}</ul>
      )}
    </>
  );
}

/** Where each number ends up over all trials: the middle 80 of 100 as a bar, the middle one as a line. */
function Chances({ found }: { found: Found }) {
  const known = found.scenarios.filter((s) => s.holds !== null);
  const solved = found.scenarios.filter((s) => s.status === 'solved');
  const rows = measured(found).map((k) => {
    const seen = solved.map((s) => s.metrics[k]).filter((v) => v !== undefined).sort((a, b) => a - b);
    const at = (q: number) => seen[Math.min(seen.length - 1, Math.floor(q * seen.length))];
    return { k, low: at(0.1), middle: at(0.5), high: at(0.9), first: seen[0], last: seen[seen.length - 1], now: found.metrics[k] };
  }).filter((r) => r.middle !== undefined);
  return (
    <>
      <p className="text-[14.5px]">{known.length > 0 && <>The plan you have still works in <b className="font-semibold">{known.filter((s) => s.holds).length} of {known.length}</b> versions. </>}An answer exists in {solved.length} of {found.scenarios.length}.</p>
      <table className="num mt-2 w-full text-left text-[13px]">
        <thead><tr>{['Best answer', 'Now', 'In 8 of 10 versions', 'Middle'].map((h) => <th key={h} className="py-2 pr-4 text-[12px] font-semibold">{h}</th>)}<th aria-hidden className="hidden w-1/3 sm:table-cell" /></tr></thead>
        <tbody>{rows.map((r) => {
          const from = Math.min(r.first, r.now), across = Math.max(r.last, r.now) - from || 1;
          const x = (v: number) => ((v - from) / across) * 100;
          return (
            <tr key={r.k} className="border-t border-line">
              <th scope="row" className="py-1.5 pr-4 font-medium">{title(r.k)}</th><td className="py-1.5 pr-4">{metricText(r.k, r.now)}</td><td className="py-1.5 pr-4 whitespace-nowrap">{metricText(r.k, r.low)} to {metricText(r.k, r.high)}</td><td className="py-1.5 pr-4">{metricText(r.k, r.middle)}</td>
              <td aria-hidden className="hidden py-1.5 sm:table-cell"><span className="relative block h-4" title={`Lowest ${metricText(r.k, r.first)}, highest ${metricText(r.k, r.last)}`}><span className="absolute top-[7px] h-[2px] bg-line" style={{ left: x(r.first) + '%', width: x(r.last) - x(r.first) + '%' }} /><span className="absolute top-1 h-2 rounded-[4px] bg-brand" style={{ left: x(r.low) + '%', width: Math.max(1, x(r.high) - x(r.low)) + '%' }} /><span className="absolute top-0 h-4 w-[3px] bg-ink" style={{ left: `calc(${x(r.now)}% - 1px)` }} /></span></td>
            </tr>
          );
        })}</tbody>
      </table>
      <p className="mt-1 hidden text-[12px] text-muted sm:block">The bar holds 8 of 10 versions, the thin line all of them, and the black mark is today's answer.</p>
    </>
  );
}

/** Each fact 10% lower and 10% higher, those that move the picked number most on top. */
function Most({ found }: { found: Found }) {
  const measures = measured(found);
  const [picked, setPicked] = useState(measures[0] ?? '');
  const y = measures.includes(picked) ? picked : measures[0];
  if (!y) return null;
  const facts = new Map<string, { less?: Scenario; more?: Scenario }>();
  for (const s of found.scenarios) {
    const less = s.name.includes('\u2212');
    const name = s.name.replace(/ [\u2212+]10%$/, '');
    facts.set(name, { ...facts.get(name), [less ? 'less' : 'more']: s });
  }
  const by = (s?: Scenario) => (s?.status === 'solved' ? s.change[y] ?? 0 : 0);
  const rows = [...facts].map(([name, f]) => ({ name, ...f, most: Math.max(Math.abs(by(f.less)), Math.abs(by(f.more))) })).sort((a, b) => b.most - a.most);
  const widest = rows[0].most || 1;
  return (
    <figure className="mb-5">
      <figcaption className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px]">
        <label className="flex items-center gap-2">What moves this most: <select value={y} onChange={(e) => setPicked(e.target.value)} className={input + ' h-8'}>{measures.map((m) => <option key={m} value={m}>{title(m)}</option>)}</select></label>
        <span className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-4 rounded-[2px] border border-ink bg-pop" /> the fact 10% lower</span>
        <span className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-4 rounded-[2px] border border-ink bg-brand" /> 10% higher</span>
      </figcaption>
      <ul className="mt-3 space-y-2">
        {rows.map((r) => (
          <li key={r.name} className="grid items-center gap-x-4 text-[13px] sm:grid-cols-[13rem_1fr]">
            <span className="font-medium">{r.name}</span>
            <span className="grid grid-cols-2">
              {[-1, 1].map((side) => (
                <span key={side} className={'flex flex-col justify-center gap-[2px] py-0.5 ' + (side < 0 ? 'items-end border-r border-ink' : 'items-start')}>
                  {([['less', r.less], ['more', r.more]] as const).map(([which, s]) => {
                    const v = by(s);
                    if (Math.sign(v) !== side) return <span key={which} className="h-[15px]" />;
                    return <span key={which} className={'flex w-full items-center gap-1.5 ' + (side < 0 ? 'flex-row-reverse' : '')}><span className={'h-2.5 border border-ink ' + (which === 'less' ? 'bg-pop ' : 'bg-brand ') + (side < 0 ? 'rounded-l-[4px]' : 'rounded-r-[4px]')} style={{ width: `${Math.max(1, (Math.abs(v) / widest) * 60)}%` }} /><span className="num text-[11.5px] leading-[15px] whitespace-nowrap">{v > 0 ? '+' : '\u2212'}{metricText(y, Math.abs(v))}</span></span>;
                  })}
                </span>
              ))}
            </span>
          </li>
        ))}
      </ul>
      {found.scenarios.some((s) => s.status !== 'solved') && <p className="mt-2 text-[12.5px] text-muted">Some versions have no answer, so they have no bar. The table names them.</p>}
    </figure>
  );
}

/** What moving one limit does to one number, a point for each solve. */
function Curve({ found, name }: { found: Found; name: string }) {
  return <Line measures={measured(found)} name={name} about={`How this changes with ${name.toLowerCase()}`} points={found.scenarios.map((s) => ({ label: s.name, x: Number(s.name.replaceAll(',', '')), values: s.status === 'solved' ? s.metrics : {} }))} />;
}

/** `bands` holds how far each number may lie below and above. */
export interface Point { label: string; x: number; values: Record<string, number>; bands?: Record<string, [number, number]> }

/** One number at a time as a line over `points`. A table with the same numbers has to stand near it. */
export function Line({ measures, name, about, points: given }: { measures: string[]; name: string; about: string; points: Point[] }) {
  const [picked, setPicked] = useState(measures[0] ?? '');
  const [over, setOver] = useState<number | null>(null);
  const y = measures.includes(picked) ? picked : measures[0];
  const points = given.map((p) => ({ ...p, v: p.values[y] as number | undefined }));
  const real = points.filter((p): p is typeof p & { v: number } => p.v !== undefined);
  if (!y || real.length < 2) return null;
  const w = 720, h = 240, left = 74, right = 24, top = 16, bottom = 34;
  const xs = points.map((p) => p.x), vs = real.flatMap((p) => [p.v, ...(p.bands?.[y] ?? [])]);
  const band = real.filter((p) => p.bands?.[y]);
  // Where points stand close together, dots would hide the line.
  const close = real.length > 45, room = Math.min(48, ((w - left - right) / real.length) * 2);
  const [x0, x1, v0, v1] = [Math.min(...xs), Math.max(...xs), Math.min(...vs), Math.max(...vs)];
  const px = (v: number) => left + ((v - x0) / (x1 - x0 || 1)) * (w - left - right);
  const py = (v: number) => h - bottom - ((v - v0) / (v1 - v0 || 1)) * (h - top - bottom);
  const shown = real.find((p) => p.x === over);
  return (
    <figure className="mb-3">
      <figcaption className="flex flex-wrap items-center gap-2 text-[13px]">
        <label className="flex items-center gap-2">{about}:
          <select value={y} onChange={(e) => setPicked(e.target.value)} className={input + ' h-8'}>{measures.map((m) => <option key={m} value={m}>{title(m)}</option>)}</select>
        </label>
        {shown && <span className="num font-semibold">{name} {shown.label}: {metricText(y, shown.v)}{shown.bands?.[y] && `, between ${metricText(y, shown.bands[y][0])} and ${metricText(y, shown.bands[y][1])}`}</span>}
      </figcaption>
      <svg viewBox={`0 0 ${w} ${h}`} onMouseLeave={() => setOver(null)} className="mt-2 w-full rounded-[8px] border-[1.5px] border-ink bg-surface" role="img" aria-label={`${title(y)} for ${real.length} values of ${name}, from ${metricText(y, real[0].v)} to ${metricText(y, real[real.length - 1].v)}. The table below holds the numbers.`}>
        {[v0, (v0 + v1) / 2, v1].map((v) => <g key={v}><line x1={left} x2={w - right} y1={py(v)} y2={py(v)} className="stroke-line" /><text x={left - 8} y={py(v) + 4} textAnchor="end" className="fill-muted text-[11px]">{metricText(y, v)}</text></g>)}
        {[points[0], points[Math.floor(points.length / 2)], points[points.length - 1]].map((p, i) => <text key={i} x={px(p.x)} y={h - 12} textAnchor={['start', 'middle', 'end'][i] as 'start'} className="fill-muted text-[11px]">{p.label}</text>)}
        {band.length > 1 && <polygon points={[...band.map((p) => `${px(p.x)},${py(p.bands![y][1])}`), ...band.toReversed().map((p) => `${px(p.x)},${py(p.bands![y][0])}`)].join(' ')} className="fill-lilac-wash" />}
        <polyline points={real.map((p) => `${px(p.x)},${py(p.v)}`).join(' ')} fill="none" strokeWidth={2} className="stroke-brand" />
        {real.map((p) => <g key={p.x} onMouseEnter={() => setOver(p.x)}><rect x={px(p.x) - room / 2} y={0} width={room} height={h} fill="transparent" />{(!close || p.x === over) && <circle cx={px(p.x)} cy={py(p.v)} r={p.x === over ? 7 : 5} strokeWidth={2} className="fill-brand stroke-surface" />}</g>)}
      </svg>
    </figure>
  );
}
