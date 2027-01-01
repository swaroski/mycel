/** The business behind the problems: who and what they touch, and what dealing with them brought. */
import { Search } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button, DemoNote, Empty, Status } from '../components/ui';
import { getImpact, getMap, getThing, type Case, type Impact as Brought, writeProblem, type Thing, type ThingOne } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useOrg } from './data';
import { Page, Remote } from './Pages';
import { money, STATES } from './Problems';
import { save } from './Solution';
import recorded from './business.recorded.json';
import { input } from './SolveFields';

const DEMO = recorded as unknown as { map: { things: Thing[]; relations: number; cases?: Case[] }; things: ThingOne[]; impact: Brought };
const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const words = (s: string) => s.replace(/_/g, ' ').toLowerCase();

/* ───────────────────────── The map ───────────────────────── */

export function BusinessMap() {
  const { id } = useParams();
  const { org } = useOrg();
  const demo = org === 'demo';
  const map = useRemote(() => (demo ? Promise.resolve(DEMO.map) : getMap()), 0, org);
  return (
    <Page wide>
      <h2 className="display mt-3 text-[clamp(2rem,5vw,3.4rem)] sm:mt-6">Who is <em>behind it</em></h2>
      <p className="mt-3 max-w-[64ch] text-[14.5px] text-ink-2">Suppliers, invoices, products and machines, as your files name them. The money beside each one is at stake in open problems with it or with what it is connected to.</p>
      {demo && <p className="mt-3"><DemoNote>Read from made-up files, recorded on 2027-01-01</DemoNote></p>}
      <Remote r={map} label="Drawing the map">{(m) => (m.things.length ? <><Cases all={m.cases ?? []} demo={demo} /><Explorer things={m.things} id={id} demo={demo} /></> : <div className="mt-8"><Empty title="The map is empty.">It fills when you follow the problems of a check whose files name suppliers, invoices, products or machines.</Empty></div>)}</Remote>
    </Page>
  );
}

/** Problems of several departments that meet in one thing, and so may have one cause. */
function Cases({ all, demo }: { all: Case[]; demo: boolean }) {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  if (!all.length) return null;
  const join = (c: Case) => writeProblem({ title: `${c.name}: ${c.problems.length} connected problems`, criterion: 'Every part is proved gone.', department: 'Several', severity: 'high', amount: null, parts: c.problems }).then((r) => navigate('/app/problems/' + r.id), (e) => setError(e instanceof Error ? e.message : String(e)));
  return (
    <section className="mt-6 rounded-[10px] border-2 border-ink bg-pop p-4 text-pop-ink">
      <h3 className="serif text-[19px]">One thing behind several departments</h3>
      <ul>{all.slice(0, 5).map((c) => (
        <li key={c.thing} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-pop-ink/30 py-2.5 text-[13.5px] first:mt-2">
          <span><Link to={'/app/map/' + c.thing} className="text-[15px] font-semibold underline underline-offset-4">{c.name}</Link><span className="block">{c.problems.length} problems in {c.departments.join(' and ')}{c.at_stake > 0 && `, with ${money(c.at_stake)} at stake`}</span></span>
          {!demo && <Button size="sm" onClick={() => join(c)}>Deal with them as one</Button>}
        </li>))}</ul>
      {error && <p role="alert" className="mt-2 text-[13px] font-semibold">{error}</p>}
    </section>
  );
}

function Explorer({ things, id, demo }: { things: Thing[]; id?: string; demo: boolean }) {
  const types = [...new Set(things.map((t) => t.type))].sort();
  const [type, setType] = useState(types.includes('supplier') ? 'supplier' : '');
  const [q, setQ] = useState('');
  const needle = q.trim().toLowerCase();
  const shown = things.filter((t) => (needle ? t.name.toLowerCase().includes(needle) : !type || t.type === type)).sort((a, b) => b.at_stake - a.at_stake || b.problems - a.problems || b.connections - a.connections);
  const open = id ?? shown[0]?.id;
  const most = Math.max(1, ...shown.map((t) => t.at_stake));
  return (
    <div className="mt-6 grid gap-x-10 gap-y-8 pb-12 lg:grid-cols-[22rem_minmax(0,1fr)]">
      <section>
        <div className="flex gap-2">
          <label className={input + ' flex min-w-0 grow items-center gap-2'}><Search size={13} className="shrink-0 text-muted" /><span className="sr-only">Search the map</span><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name" className="w-full min-w-0 bg-transparent outline-none" /></label>
          <select aria-label="Kind" value={type} onChange={(e) => setType(e.target.value)} className={input + ' max-w-36'}><option value="">everything</option>{types.map((t) => <option key={t} value={t}>{words(t)}</option>)}</select>
        </div>
        <ul className="mt-2 max-h-[34rem] overflow-y-auto border-y-[1.5px] border-ink">
          {shown.slice(0, 200).map((t) => (
            <li key={t.id} className="border-b border-line last:border-0">
              <Link to={'/app/map/' + t.id} aria-current={t.id === open || undefined} className={'relative block px-2.5 py-2 ' + (t.id === open ? 'bg-brand text-brand-ink' : 'hover:bg-lilac-wash')}>
                <span className="flex items-baseline justify-between gap-3"><span className="min-w-0 truncate text-[14px] font-medium">{t.name}</span><span className="num shrink-0 text-[13px] font-semibold">{t.at_stake ? money(t.at_stake) : ''}</span></span>
                <span className={'block text-[12px] ' + (t.id === open ? 'opacity-80' : 'text-muted')}>{t.problems} {t.problems === 1 ? 'problem' : 'problems'}, {t.connections} {t.connections === 1 ? 'connection' : 'connections'}</span>
                {t.at_stake > 0 && <span aria-hidden className={'absolute bottom-0 left-0 h-[3px] ' + (t.id === open ? 'bg-pop' : 'bg-ember')} style={{ width: `${(t.at_stake / most) * 100}%` }} />}
              </Link>
            </li>
          ))}
          {!shown.length && <li className="px-2 py-6 text-center text-[13px] text-muted">Nothing has that name.</li>}
        </ul>
        {shown.length > 200 && <p className="mt-2 text-[12px] text-muted">The first 200 of {shown.length}. Search to find the others.</p>}
      </section>
      {open && <One key={open} id={open} demo={demo} />}
    </div>
  );
}

function One({ id, demo }: { id: string; demo: boolean }) {
  const load = () => {
    if (!demo) return getThing(id);
    const found = DEMO.things.find((t) => t.id === id);
    return found ? Promise.resolve(found) : Promise.reject(new Error('That is not in the demonstration.'));
  };
  const one = useRemote(load, 0, id + demo);
  return (
    <Remote r={one} label="Opening">{(t) => (
      <section className="min-w-0">
        <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
          <div><p className="text-[13px] text-muted">{words(t.type)}, in your files since {ago(t.first_seen)}</p><h3 className="display text-[clamp(1.5rem,3vw,2.2rem)]">{t.name}</h3></div>
          {t.at_stake > 0 && <p className="text-right"><span className="display num block text-[clamp(1.5rem,3vw,2.2rem)]">{money(t.at_stake)}</span><span className="text-[12px] text-muted">at stake</span></p>}
        </header>
        <Wheel t={t} />
        {t.problems.length > 0 && (
          <div className="mt-6"><h4 className={heading}>Open problems with it, or with what it touches</h4>
            <ul>{t.problems.map((p) => <li key={p.id} className="border-b border-line"><Link to={'/app/problems/' + p.id} className="group grid grid-cols-[1fr_auto] gap-x-4 py-2.5"><span className="font-medium group-hover:text-brand">{p.title}</span><span className="num font-semibold">{p.amount ? money(p.amount) : ''}</span><Status status={STATES[p.state][0]} tone={STATES[p.state][1]} /></Link></li>)}</ul></div>
        )}
        <div className="mt-6"><h4 className={heading}>Where this was read</h4>
          <div className="max-h-80 overflow-auto"><table className="w-full text-left text-[13px]"><thead className="text-[12px] text-muted"><tr>{['Connection', 'File', 'Last seen'].map((h) => <th key={h} className="py-1.5 pr-4 font-medium">{h}</th>)}</tr></thead>
            <tbody>{t.links.map((l) => <tr key={l.relation + l.outward + l.id} className="border-t border-line"><td className="py-1.5 pr-4">{l.outward ? <>{t.name} <i>{words(l.relation)}</i> <Link className="font-medium hover:text-brand" to={'/app/map/' + l.id}>{l.name}</Link></> : <><Link className="font-medium hover:text-brand" to={'/app/map/' + l.id}>{l.name}</Link> <i>{words(l.relation)}</i> {t.name}</>}</td><td className="py-1.5 pr-4">{demo ? l.place : <Link to={'/app/solve/' + l.solve} className="underline underline-offset-4">{l.place}</Link>}</td><td className="py-1.5 whitespace-nowrap">{ago(l.last_seen)}</td></tr>)}</tbody></table></div>
          {t.link_count > t.links.length && <p className="mt-2 text-[12px] text-muted">The first {t.links.length} of {t.link_count}.</p>}
        </div>
      </section>
    )}</Remote>
  );
}

const ROOM = 16;

/** What is connected to it, the ones with problems first. The table below says the same in words. */
function Wheel({ t }: { t: ThingOne }) {
  const navigate = useNavigate();
  const near = [...new Map(t.links.map((l) => [l.id, l])).values()].sort((a, b) => b.problems - a.problems).slice(0, ROOM);
  const all = new Set(t.links.map((l) => l.id)).size;
  const at = (i: number) => { const a = (i / near.length) * 2 * Math.PI - Math.PI / 2 + Math.PI / Math.max(near.length, 1); return [400 + Math.cos(a) * 235, 190 + Math.sin(a) * 145] as const; };
  const cut = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s);
  return (
    <figure className="mt-3 hidden rounded-[10px] border-2 border-ink bg-surface sm:block">
      <svg viewBox="0 0 800 380" className="block w-full" role="img" aria-label={`${t.name} and ${near.length} of its ${all} connections`}>
        {near.map((l, i) => { const [x, y] = at(i); return <line key={l.id} x1="400" y1="190" x2={x} y2={y} stroke={l.problems ? 'var(--ember)' : 'var(--line-2)'} strokeWidth={l.problems ? 2.5 : 1.5} />; })}
        {near.map((l, i) => {
          const [x, y] = at(i);
          const right = x > 401;
          return (
            <g key={l.id} onClick={() => navigate('/app/map/' + l.id)} className="cursor-pointer">
              <circle cx={x} cy={y} r={l.problems ? 11 : 8} fill={l.problems ? 'var(--ember)' : 'var(--lilac)'} stroke="var(--ink)" strokeWidth="1.5" />
              {l.problems > 0 && <text x={x} y={y + 4} textAnchor="middle" fontSize="11" fontWeight="700" fill="var(--paper)">{l.problems}</text>}
              <text x={x + (right ? 17 : -17)} y={y + 1} textAnchor={right ? 'start' : 'end'} fontSize="13" fontWeight="600" fill="var(--ink)">{cut(l.name, 22)}</text>
              <text x={x + (right ? 17 : -17)} y={y + 15} textAnchor={right ? 'start' : 'end'} fontSize="11" fill="var(--muted)">{words(l.relation)}</text>
            </g>
          );
        })}
        <circle cx="400" cy="190" r="30" fill="var(--brand)" stroke="var(--ink)" strokeWidth="2" />
        <text x="400" y="197" textAnchor="middle" fontSize="20" fontWeight="700" fill="var(--brand-ink)" fontFamily="var(--font-display)">{t.name.slice(0, 1).toUpperCase()}</text>
      </svg>
      {all > near.length && <figcaption className="border-t border-line px-3 py-1.5 text-[12px] text-muted">{near.length} of {all} connections, those with problems first. All are in the table below.</figcaption>}
    </figure>
  );
}

/* ───────────────────────── What it brought ───────────────────────── */

const KINDS: Record<keyof Brought['measured'], string> = { saved: 'Saved', recovered: 'Got back', earned: 'Earned', hours: 'Hours saved', spent: 'Spent on fixes', net: 'In all' };

export function Impact() {
  const { org } = useOrg();
  const demo = org === 'demo';
  const all = useRemote(() => (demo ? Promise.resolve(DEMO.impact) : getImpact()), 0, org);
  return <Page wide>{demo && <p className="mt-3"><DemoNote>Recorded on 2027-01-01 with made-up files</DemoNote></p>}<Remote r={all} label="Adding it up">{(i) => <Ledger i={i} />}</Remote></Page>;
}

function Ledger({ i }: { i: Brought }) {
  const removed = i.no_longer_at_stake.proved_by_a_check + i.no_longer_at_stake.seen_by_a_person;
  const figures: [string, number, string][] = [
    ['Measured', i.measured.net, 'Somebody wrote down the figure and where it comes from. What fixes cost is taken off.'],
    ['No longer at stake', removed, `${money(i.no_longer_at_stake.proved_by_a_check)} proved by later checks, ${money(i.no_longer_at_stake.seen_by_a_person)} seen by a person. It may not be money you gained.`],
    ['Promised', i.promised, 'What approved plans are expected to bring. Nothing of it is proved yet.'],
  ];
  return (
    <div className="pb-12">
      <h2 className="display mt-3 text-[clamp(2rem,5vw,3.4rem)] sm:mt-6">{i.proved} {i.proved === 1 ? 'problem' : 'problems'} <em>proved gone</em></h2>
      <p className="mt-3 max-w-[64ch] text-[14.5px] text-ink-2">These three figures are kept apart, because adding them up would count the same money more than once.</p>
      <dl className="mt-7 grid border-y-2 border-ink md:grid-cols-3">{figures.map(([name, n, about], k) => <div key={name} className={'px-4 py-5 ' + (k ? 'border-t border-ink md:border-t-0 md:border-l' : 'bg-pop text-pop-ink')}><dt className="text-[13px] font-semibold">{name}</dt><dd className="display num mt-1 text-[clamp(1.9rem,3.5vw,3rem)]">{money(n)}</dd><dd className="mt-1 max-w-[38ch] text-[12.5px] opacity-80">{about}</dd></div>)}</dl>
      <dl className="mt-6 flex flex-wrap gap-x-12 gap-y-3 text-[13.5px]">
        {(['saved', 'recovered', 'earned', 'hours', 'spent'] as const).filter((k) => i.measured[k]).map((k) => <div key={k}><dt className="text-muted">{KINDS[k]}</dt><dd className="num text-[17px] font-semibold">{money(i.measured[k])}</dd></div>)}
        {i.median_days !== null && <div><dt className="text-muted">Typical time to proof</dt><dd className="num text-[17px] font-semibold">{i.median_days < 1 ? 'under a day' : `${Math.round(i.median_days)} days`}</dd></div>}
        <div><dt className="text-muted">Came back after a fix</dt><dd className="num text-[17px] font-semibold">{i.came_back}</dd></div>
      </dl>
      {!!i.months?.length && (
        <section className="mt-9">
          <div className="flex flex-wrap items-end justify-between gap-3 border-b-[1.5px] border-ink pb-1.5"><h3 className="serif text-[18px]">Month by month</h3><Button size="sm" variant="outline" onClick={() => save('mycel-months', i.months!.map((m) => ({ month: m.month, found: m.found, proved_gone: m.proved, came_back: m.came_back, measured: m.net, hours_saved: m.hours })))}>Save as CSV</Button></div>
          <div className="overflow-x-auto"><table className="w-full min-w-[34rem] text-left text-[13px]"><thead className="text-[12px] text-muted"><tr>{['Month', 'Found', 'Proved gone', 'Came back', 'Measured', 'Hours saved'].map((h, k) => <th key={h} className={'py-1.5 pr-4 font-medium ' + (k ? 'text-right' : '')}>{h}</th>)}</tr></thead>
            <tbody>{i.months.map((m) => <tr key={m.month} className="border-t border-line"><th scope="row" className="py-2 pr-4 font-semibold">{new Date(m.month + '-15').toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</th>{[m.found, m.proved, m.came_back, m.net, m.hours].map((n, k) => <td key={k} className="num py-2 pr-4 text-right">{money(n)}</td>)}</tr>)}</tbody></table></div>
        </section>
      )}
      <h3 className={heading + ' mt-9'}>What was measured</h3>
      {i.entries.length === 0 ? <p className="mt-3 text-[13.5px] text-muted">Nothing yet. Once a problem is proved gone, its page asks what that brought.</p> : (
        <div className="overflow-x-auto"><table className="w-full min-w-[44rem] text-left text-[13px]"><thead className="text-[12px] text-muted"><tr>{['Problem', 'Kind', 'Amount', 'Period', 'How it was measured'].map((h) => <th key={h} className="py-1.5 pr-4 font-medium">{h}</th>)}</tr></thead>
          <tbody>{i.entries.map((e, k) => <tr key={k} className="border-t border-line align-top"><td className="py-2 pr-4"><Link to={'/app/problems/' + e.problem} className="font-medium hover:text-brand">{e.title}</Link></td><td className="py-2 pr-4">{KINDS[e.kind]}</td><td className="num py-2 pr-4 font-semibold">{money(e.amount)}</td><td className="py-2 pr-4 whitespace-nowrap">{e.from} to {e.until}</td><td className="py-2">{e.measured}</td></tr>)}</tbody></table></div>
      )}
    </div>
  );
}
