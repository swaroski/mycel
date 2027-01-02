/** The Problem Center: what was found, what is done about it, and the proof that it is gone. */
import { ArrowRight, Check, Plus, Search } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button, DemoNote, Empty, Status, type Tone } from '../components/ui';
import {
  actOnProblem, carryOutPlan, getProblem, investigateProblem, listProblems, trackProblems, undoPlan, writeProblem,
  type BusinessProblem, type Certainty, type GainKind, type ProblemAct, type ProblemList, type ProblemPlan, type ProblemShort, type ProblemState, type Severity, listSolves,
} from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useDecides, useOrg } from './data';
import { Page, Remote, Seg } from './Pages';
import recorded from './problems.recorded.json';
import { input } from './SolveFields';
import { title as solverName } from './solve';

const DEMO = recorded as unknown as { list: ProblemList; problems: BusinessProblem[] };
const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const money = (n: number) => n.toLocaleString(undefined, n < 100 && !Number.isInteger(n) ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { maximumFractionDigits: 0 });
const words = (s: string) => s.replace(/_/g, ' ');
const Wrong = ({ text }: { text: string }) => (text ? <p role="alert" className="border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p> : null);

export const STATES: Record<ProblemState, [label: string, tone: Tone]> = {
  DETECTED: ['New', 'waiting'],
  TRIAGED: ['Looked at', 'idle'],
  INVESTIGATING: ['Looking for the cause', 'active'],
  ROOT_CAUSE_IDENTIFIED: ['Cause known', 'active'],
  SOLUTIONS_GENERATED: ['Plans ready', 'active'],
  SIMULATING: ['Trying plans out', 'active'],
  AWAITING_APPROVAL: ['Needs your approval', 'waiting'],
  EXECUTING: ['Being fixed', 'active'],
  VERIFYING: ['Waiting for proof', 'waiting'],
  RESOLVED: ['Gone', 'done'],
  MONITORING: ['Gone, in view', 'done'],
  REOPENED: ['Back again', 'failed'],
  BLOCKED: ['On hold', 'failed'],
  ESCALATED: ['Passed up', 'waiting'],
  DISMISSED: ['Set aside', 'idle'],
  FAILED: ['The fix failed', 'failed'],
};
const GROUPS: [string, ProblemState[]][] = [
  ['Needs a decision', ['AWAITING_APPROVAL', 'REOPENED', 'ESCALATED', 'BLOCKED', 'FAILED']],
  ['New', ['DETECTED']],
  ['Being worked on', ['TRIAGED', 'INVESTIGATING', 'ROOT_CAUSE_IDENTIFIED', 'SOLUTIONS_GENERATED', 'SIMULATING', 'EXECUTING']],
  ['Waiting for proof', ['VERIFYING']],
  ['Closed', ['RESOLVED', 'MONITORING', 'DISMISSED']],
];
const CLOSED = GROUPS[4][1];
const RANK: Record<Severity, number> = { critical: 3, high: 2, medium: 1, low: 0 };
const SEVERITY: Record<Severity, string> = { critical: 'bg-ember text-paper', high: 'bg-ember-wash text-ember', medium: 'bg-amber-wash text-amber', low: 'bg-sunk text-ink-2' };

const Level = ({ level }: { level: Severity }) => <span className={'inline-block w-[4.6rem] shrink-0 rounded-[4px] border border-ink px-1.5 text-center text-[11.5px] font-semibold ' + SEVERITY[level]}>{level}</span>;

/* ───────────────────────── All of them ───────────────────────── */

export function Problems() {
  const { org } = useOrg();
  const demo = org === 'demo';
  const all = useRemote(() => (demo ? Promise.resolve(DEMO.list) : listProblems()), demo ? 0 : 5000, org);
  return <Page wide><Remote r={all} label="Opening the problems">{(list, refresh) => <Center list={list} demo={demo} refresh={refresh} />}</Remote></Page>;
}

const STAKES: [Certainty, string, string][] = [
  ['confirmed', 'Confirmed', 'The files prove it'],
  ['suspected', 'Suspected', 'Somebody has to check'],
  ['opportunity', 'To gain', 'Nothing is wrong, and it could be better'],
];

function Center({ list, demo, refresh }: { list: ProblemList; demo: boolean; refresh: () => void }) {
  const [q, setQ] = useState('');
  const [department, setDepartment] = useState('');
  const [certainty, setCertainty] = useState<Certainty | ''>('');
  const [sort, setSort] = useState<'money' | 'severity' | 'newest'>('severity');
  const [by, setBy] = useState<'stage' | 'record'>('stage');
  const [picked, setPicked] = useState<string[]>([]);
  const [writing, setWriting] = useState(false);
  const real = list.problems.filter((p) => !p.merged_into);
  const open = real.filter((p) => !CLOSED.includes(p.state));
  const needle = q.trim().toLowerCase();
  const order = { money: (p: ProblemShort) => p.amount ?? 0, severity: (p: ProblemShort) => RANK[p.severity] * 1e12 + (p.amount ?? 0), newest: (p: ProblemShort) => Date.parse(p.first_at) }[sort];
  const shown = real
    .filter((p) => (!department || p.department === department) && (!certainty || p.certainty === certainty) && (!needle || `${p.title} ${p.kind} ${p.owner} ${p.entities.map((e) => e.name).join(' ')}`.toLowerCase().includes(needle)))
    .sort((a, b) => order(b) - order(a));
  const groups = by === 'stage' ? GROUPS.map(([name, states]) => [name, shown.filter((p) => states.includes(p.state))] as const) : clusters(shown.filter((p) => !CLOSED.includes(p.state)));
  const gone = real.filter((p) => ['RESOLVED', 'MONITORING'].includes(p.state)).length;

  return (
    <div className="pb-12">
      <header className="grid items-end gap-x-10 gap-y-5 pt-3 sm:pt-6 lg:grid-cols-[minmax(0,1fr)_auto]">
        <div>
          <h2 className="display text-[clamp(2rem,5vw,3.4rem)]">{open.length === 0 ? <>Nothing is <em>open</em></> : <>{open.length} open, <em>{gone} proved gone</em></>}</h2>
          <p className="mt-3 max-w-[60ch] text-[14.5px] text-ink-2">A problem closes when a later check of newer files no longer finds it, or when a person writes down what they saw.</p>
        </div>
        {!demo && <div className="flex flex-wrap gap-2"><Button to="/app/checkup" variant="outline">Look for problems in files</Button><Button onClick={() => setWriting(!writing)} aria-expanded={writing}><Plus size={14} /> Write one down</Button></div>}
      </header>
      {demo && <p className="mt-4"><DemoNote>Real checks of made-up files, recorded on 2027-01-01</DemoNote></p>}
      {writing && <WriteDown />}

      <dl className="mt-7 grid border-y-2 border-ink sm:grid-cols-3">
        {STAKES.map(([key, label, about], i) => (
          <button key={key} type="button" aria-pressed={certainty === key} onClick={() => setCertainty(certainty === key ? '' : key)} className={'group px-4 py-4 text-left ' + (i ? 'border-t border-ink sm:border-t-0 sm:border-l ' : '') + (certainty === key ? 'bg-pop text-pop-ink' : 'hover:bg-lilac-wash')}>
            <dt className="flex items-baseline justify-between gap-3 text-[13px] font-semibold">{label}<span className="num font-normal opacity-75">{open.filter((p) => p.certainty === key).length}</span></dt>
            <dd className="display num mt-1 text-[clamp(1.7rem,3vw,2.5rem)]">{list.exposure[key] ? money(list.exposure[key]) : <span className="opacity-40">0</span>}</dd>
            <dd className="text-[12px] opacity-75">{about}</dd>
          </button>
        ))}
      </dl>

      {real.length === 0 ? (
        <div className="mt-8"><Start detectors={list.detectors} /></div>
      ) : (
        <>
          <div className="sticky top-0 z-10 -mx-2 mt-5 flex flex-wrap items-center gap-2 bg-paper px-2 py-2.5">
            <label className={input + ' flex grow basis-52 items-center gap-2 sm:max-w-72'}><Search size={13} className="shrink-0 text-muted" /><span className="sr-only">Search the problems</span><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Invoice, supplier, owner" className="w-full bg-transparent outline-none" /></label>
            <select aria-label="Department" value={department} onChange={(e) => setDepartment(e.target.value)} className={input}><option value="">All departments</option>{[...new Set(real.map((p) => p.department))].sort().map((d) => <option key={d}>{d}</option>)}</select>
            <select aria-label="Order" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)} className={input}><option value="severity">Worst first</option><option value="money">Most money first</option><option value="newest">Newest first</option></select>
            <span className="sm:ml-auto"><Seg label="Group by" value={by} onChange={setBy} options={[['stage', 'By stage'], ['record', 'By what they touch']]} /></span>
          </div>
          {picked.length > 0 && <Bulk chosen={real.filter((p) => picked.includes(p.id))} done={() => { setPicked([]); refresh(); }} />}
          {groups.every(([, ps]) => ps.length === 0) && <p className="py-10 text-center text-[13.5px] text-muted">No problem matches that.</p>}
          {groups.map(([name, ps]) => ps.length > 0 && (
            <section key={name} className="mt-7">
              <h3 className={heading + ' flex items-baseline justify-between'}>{name}<span className="num font-sans text-[13px] font-normal text-muted">{ps.length}</span></h3>
              <ul>{ps.map((p) => <Line key={p.id} p={p} picked={picked.includes(p.id)} pick={demo ? undefined : (on) => setPicked(on ? [...picked, p.id] : picked.filter((i) => i !== p.id))} />)}</ul>
            </section>
          ))}
        </>
      )}
    </div>
  );
}

/** Problems that share a record, largest group first. Each is listed once, under the record most of them share. */
function clusters(ps: ProblemShort[]): [string, ProblemShort[]][] {
  const left = new Set(ps);
  const out: [string, ProblemShort[]][] = [];
  const touching = new Map<string, ProblemShort[]>();
  for (const p of ps) for (const e of p.entities) touching.set(e.name, [...(touching.get(e.name) ?? []), p]);
  for (const [name, group] of [...touching].sort((a, b) => b[1].length - a[1].length)) {
    const mine = group.filter((p) => left.has(p));
    if (mine.length < 2) continue;
    mine.forEach((p) => left.delete(p));
    out.push([name, mine]);
  }
  return [...out, ['On their own', [...left]]];
}

function Line({ p, picked, pick }: { p: ProblemShort; picked?: boolean; pick?: (on: boolean) => void }) {
  const [label, tone] = STATES[p.state];
  return (
    <li className="flex items-center gap-3 border-b border-line">
      {pick && <input type="checkbox" checked={picked} onChange={(e) => pick(e.target.checked)} aria-label={`Select: ${p.title}`} className="size-4 shrink-0 accent-brand" />}
      <Link to={'/app/problems/' + p.id} className="group grid min-w-0 grow grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 py-3 md:grid-cols-[auto_minmax(0,1fr)_9.5rem_7rem]">
        <span className="hidden md:block"><Level level={p.severity} /></span>
        <span className="min-w-0">
          <span className="block text-[14.5px] font-medium group-hover:text-brand">{p.title}</span>
          <span className="block text-[12px] text-muted">{[p.department, p.certainty === 'suspected' && 'suspected', p.owner && `with ${p.owner}`, p.times > 1 && `found ${p.times} times`, p.due && (CLOSED.includes(p.state) ? `was due ${p.due}` : dueIn(p.due).text), `first seen ${ago(p.first_at)}`].filter(Boolean).join(', ')}</span>
        </span>
        <span className="num text-right text-[15px] font-semibold md:order-last">{p.amount ? money(p.amount) : ''}</span>
        <Status status={label} tone={tone} />
      </Link>
    </li>
  );
}

function Bulk({ chosen, done }: { chosen: ProblemShort[]; done: () => void }) {
  const [error, setError] = useState('');
  const [owner, setOwner] = useState('');
  async function each(act: ProblemAct) {
    const failed: string[] = [];
    for (const p of chosen) await actOnProblem(p.id, p.version, act).catch((e) => failed.push(`${p.title}: ${message(e)}`));
    if (failed.length) setError(failed.join('. '));
    else done();
  }
  return (
    <div className="space-y-2 rounded-[10px] border-2 border-ink bg-lilac-wash p-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[13.5px] font-semibold">{chosen.length} selected</span>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void each({ act: 'triage', owner }); }}><input value={owner} onChange={(e) => setOwner(e.target.value)} required maxLength={80} aria-label="Who takes them" placeholder="Who takes them" className={input + ' w-40'} /><Button type="submit" size="sm" variant="outline" className="h-9">Assign</Button></form>
        <Say label="Set aside" ask="Why are these no problem?" variant="quiet" onSay={(why) => each({ act: 'dismiss', why })} />
      </div>
      <Wrong text={error} />
    </div>
  );
}

function Start({ detectors }: { detectors: ProblemList['detectors'] }) {
  if (!detectors.length) return <Empty title="Nothing looks for problems yet.">This server has no solvers installed. You can still write a problem down.</Empty>;
  return (
    <section>
      <h3 className={heading}>What can look for problems</h3>
      <p className="mt-2 max-w-[68ch] text-[13.5px] text-ink-2">Give one of these your files. On the result, choose to take its findings in. Put that result under watch, and every new file is checked without you.</p>
      <ul className="mt-2 grid gap-x-10 md:grid-cols-2">
        {detectors.map((d) => (
          <li key={d.name} className="border-b border-line"><Link to={'/app/solve?solver=' + d.name} className="group flex items-start justify-between gap-4 py-3"><span><span className="block text-[14.5px] font-semibold group-hover:text-brand">{solverName(d.name)}</span><span className="block text-[12.5px] text-ink-2">{d.summary}</span></span><ArrowRight size={15} className="mt-1 shrink-0" /></Link></li>
        ))}
      </ul>
    </section>
  );
}

function WriteDown() {
  const navigate = useNavigate();
  const [f, setF] = useState({ title: '', criterion: '', department: '', severity: 'medium' as Severity, amount: '' });
  const [error, setError] = useState('');
  const field = (key: keyof typeof f) => ({ value: f[key], onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [key]: e.target.value }), className: input + ' mt-1 w-full' });
  return (
    <form
      className="mt-5 grid gap-4 rounded-[10px] border-2 border-ink bg-surface p-4 shadow-lift sm:grid-cols-6"
      onSubmit={(e) => { e.preventDefault(); writeProblem({ ...f, amount: f.amount ? Number(f.amount) : null }).then(({ id }) => navigate('/app/problems/' + id), (e) => setError(message(e))); }}
    >
      <label className="text-[12.5px] font-semibold sm:col-span-6">What is wrong<input required maxLength={2000} {...field('title')} placeholder="Two customers were billed for the same delivery" /></label>
      <label className="text-[12.5px] font-semibold sm:col-span-6">How will you know that it is gone<input required maxLength={2000} {...field('criterion')} placeholder="Both customers have the right invoice" /></label>
      <label className="text-[12.5px] font-semibold sm:col-span-2">Department<input maxLength={40} {...field('department')} placeholder="Finance" /></label>
      <label className="text-[12.5px] font-semibold sm:col-span-2">How bad<select {...field('severity')}>{Object.keys(RANK).map((s) => <option key={s}>{s}</option>)}</select></label>
      <label className="text-[12.5px] font-semibold sm:col-span-2">Money at stake, if you know it<input type="number" min="0" step="any" {...field('amount')} /></label>
      <div className="flex items-center gap-3 sm:col-span-6"><Button type="submit">Write it down</Button><Wrong text={error} /></div>
    </form>
  );
}

/* ───────────────────────── One of them ───────────────────────── */

/** A button that first asks for the words to go with it. */
function Say({ label, ask, onSay, variant = 'outline', min = 1 }: { label: string; ask: string; onSay: (words: string) => void | Promise<void>; variant?: 'solid' | 'outline' | 'quiet' | 'danger'; min?: number }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  if (!open) return <Button size="sm" variant={variant} className="h-9" onClick={() => setOpen(true)}>{label}</Button>;
  return (
    <form className="w-full max-w-xl" onSubmit={(e) => { e.preventDefault(); void onSay(text.trim()); setOpen(false); setText(''); }}>
      <label className="text-[12.5px] font-semibold">{ask}<textarea autoFocus required minLength={min} maxLength={2000} rows={2} value={text} onChange={(e) => setText(e.target.value)} className={input + ' mt-1 h-auto w-full py-2 font-normal'} /></label>
      <span className="mt-1.5 flex gap-2"><Button type="submit" size="sm">{label}</Button><Button size="sm" variant="quiet" onClick={() => setOpen(false)}>Cancel</Button></span>
    </form>
  );
}

export function ProblemOne() {
  const { id = '' } = useParams();
  const { org } = useOrg();
  const demo = org === 'demo';
  const load = () => {
    if (!demo) return getProblem(id);
    const found = DEMO.problems.find((p) => p.id === id);
    return found ? Promise.resolve(found) : Promise.reject(new Error('That problem is not in the demonstration.'));
  };
  const one = useRemote(load, demo ? 0 : 4000, org + id);
  return (
    <Page wide>
      <Link to="/app/problems" className="text-[13px] text-muted hover:text-ink">All problems</Link>
      <Remote r={one} label="Opening the problem">{(p, refresh) => <Detail key={p.id} p={p} demo={demo} refresh={refresh} />}</Remote>
    </Page>
  );
}

const TRACK: [string, (p: BusinessProblem) => boolean][] = [
  ['Found', () => true],
  ['Cause', (p) => p.causes.some((c) => c.verdict === 'supported')],
  ['Plan', (p) => p.chosen !== null],
  ['Approved', (p) => p.approval !== null],
  ['Carried out', (p) => p.done !== null],
  ['Proved gone', (p) => p.proof !== null],
];

function Detail({ p, demo, refresh }: { p: BusinessProblem; demo: boolean; refresh: () => void }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function run(work: () => Promise<unknown>) {
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (e) {
      setError(message(e));
    }
    setBusy(false);
    refresh();
  }
  const act = (a: ProblemAct) => run(() => actOnProblem(p.id, p.version, a));
  const [label, tone] = STATES[p.state];
  return (
    <article className="pb-14">
      <header className="mt-3 grid gap-x-10 gap-y-4 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
        <div>
          <p className="flex flex-wrap items-center gap-3 text-[13px] text-muted"><Level level={p.severity} /><Status status={label} tone={tone} /><span>{p.department}</span>{demo && <DemoNote>Recorded</DemoNote>}</p>
          <h2 className="display mt-2 max-w-[24ch] text-[clamp(1.8rem,4vw,3rem)]">{p.title}</h2>
        </div>
        {p.amount ? <p className="lg:text-right"><span className="display num block text-[clamp(2rem,4vw,3.2rem)]">{money(p.amount)}</span><span className="text-[12.5px] text-muted">{p.certainty === 'opportunity' ? 'could be gained' : p.certainty === 'suspected' ? 'at stake, if it is true' : 'at stake'}</span></p> : null}
      </header>

      <ol className="mt-7 grid grid-cols-3 gap-y-3 sm:grid-cols-6" aria-label="How far it is">
        {TRACK.map(([name, test]) => {
          const on = test(p);
          return <li key={name} className={'border-t-4 pt-1.5 text-[12.5px] ' + (on ? 'border-brand font-semibold' : 'border-line-2 text-muted')}>{on && <Check size={12} className="mr-1 inline text-brand" />}{name}<span className="sr-only">{on ? ', done' : ', open'}</span></li>;
        })}
      </ol>

      {p.merged_into ? <p className="mt-6 rounded-[10px] border-2 border-ink bg-lilac-wash p-4 text-[14px]">This is the same as another problem. <Link className="font-semibold underline underline-offset-4" to={'/app/problems/' + p.merged_into}>Open that one</Link></p> : <Next p={p} demo={demo} busy={busy} act={act} investigate={() => run(() => investigateProblem(p.id, p.version))} carry={() => run(() => carryOutPlan(p.id, p.version))} />}
      <div className="mt-2"><Wrong text={error} /></div>

      <div className="mt-8 grid gap-x-12 gap-y-9 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-9">
          <Shown p={p} demo={demo} />
          {!!p.playbook?.length && !CLOSED.includes(p.state) && <section><h3 className={heading}>How to look into it</h3><ol className="mt-2 list-decimal space-y-1 pl-5 text-[13.5px]">{p.playbook.map((s) => <li key={s}>{s}</li>)}</ol></section>}
          <Causes p={p} demo={demo} act={act} />
          <Plans p={p} demo={demo} act={act} undo={() => run(() => undoPlan(p.id, p.version))} />
          {p.proof && <Gains p={p} demo={demo} act={act} />}
          <Notes p={p} demo={demo} act={act} />
        </div>
        <aside className="space-y-8 text-[13px]">
          <Facts p={p} demo={demo} act={act} />
          {p.linked.length > 0 && <Others name="Linked to" list={p.linked} />}
          {p.near.length > 0 && <Others name="Touching the same records" list={p.near} merge={demo || p.merged_into ? undefined : (into) => act({ act: 'merge', into })} />}
          <section>
            <h3 className={heading}>History</h3>
            <ol className="mt-2 space-y-2.5 border-l-[1.5px] border-line-2 pl-3.5">{[...p.history].reverse().map((s, i) => <li key={i}><span className="font-semibold">{STATES[s.to][0]}</span> <span className="text-muted">{ago(s.at)}, by {by(s.by)}</span><span className="block text-ink-2">{s.note}</span></li>)}</ol>
          </section>
        </aside>
      </div>
    </article>
  );
}

const by = (who: string) => (/^[a-z]+(-[a-z]+)+$/.test(who) && !who.startsWith('worker') ? solverName(who) : who);

/** The one thing to do now. */
function Next({ p, demo, busy, act, investigate, carry }: { p: BusinessProblem; demo: boolean; busy: boolean; act: (a: ProblemAct) => void; investigate: () => void; carry: () => void }) {
  const box = (title: string, text: React.ReactNode, actions?: React.ReactNode, loud = false) => (
    <section className={'mt-6 rounded-[10px] border-2 border-ink p-4 shadow-lift sm:p-5 ' + (loud ? 'bg-pop text-pop-ink' : 'bg-surface')}>
      <h3 className="serif text-[21px]">{title}</h3>
      <div className="mt-1 max-w-[75ch] text-[14px]">{text}</div>
      {!demo && actions && <div className="mt-4 flex flex-wrap items-end gap-2.5">{actions}</div>}
    </section>
  );
  const aside = <><Say label="Set aside" ask="Why is this no problem?" variant="quiet" onSay={(why) => act({ act: 'dismiss', why })} /><Say label="Put on hold" ask="What is it waiting for?" variant="quiet" onSay={(why) => act({ act: 'block', why })} /></>;
  const look = <Button variant="outline" disabled={busy} onClick={investigate}>Have agents look for the cause</Button>;
  switch (p.state) {
    case 'AWAITING_APPROVAL':
      return box('Approve this plan?', <p><b>{p.chosen !== null && p.plans[p.chosen].title}</b></p>, <><Approve busy={busy} act={act} /><Say label="Send it back" ask="What should be different?" onSay={(why) => act({ act: 'send_back', why })} /></>, true);
    case 'EXECUTING':
      return box('Carry out the plan', <p>{p.chosen !== null && p.plans[p.chosen].title.replace(/([^.!?])$/, '$1.')} When that is done, say what was done. The problem stays open until there is proof.{(p.level ?? 3) < 3 && <> <NotAllowed /></>}</p>, <><Button variant="outline" disabled={busy || (p.level ?? 3) < 3 || p.work.some((w) => w.for !== 'cause' && w.status === 'running')} onClick={carry}>Have an agent carry it out</Button><Say label="It was carried out" ask="What was done, by whom and when?" variant="solid" onSay={(note) => act({ act: 'done', note })} /><Say label="It did not work" ask="What went wrong?" variant="quiet" onSay={(why) => act({ act: 'fail', why })} /></>);
    case 'VERIFYING':
      return box('Is it gone?', p.solver
        ? <p>Give {solverName(p.solver)} files from after the fix. If it no longer finds the problem in them, the problem closes by itself. A watch does this with every new file.</p>
        : <p>It was to be gone when: {p.criterion}</p>, <>
        {p.solver && <Button to={`/app/solve?from=${p.latest.solve}`}>Check newer files</Button>}
        <Say label="I saw that it is gone" ask="What did you look at, and what did you see there?" min={10} variant={p.solver ? 'outline' : 'solid'} onSay={(saw) => act({ act: 'confirm', saw })} />
        <Say label="It is still there" ask="What did you see?" variant="quiet" onSay={(saw) => act({ act: 'still_there', saw })} />
      </>);
    case 'RESOLVED':
    case 'MONITORING':
      return box(p.proof?.how === 'run' ? 'Proved gone by a later check' : 'A person saw that it is gone', <p>{p.proof?.how === 'person' ? `"${p.proof.text}"` : p.proof?.text} {p.proof?.solve && <Link to={'/app/solve/' + p.proof.solve} className="font-semibold underline underline-offset-4">See that check</Link>}</p>, <>
        {p.state === 'RESOLVED' && <Button size="sm" className="h-9" variant="outline" disabled={busy} onClick={() => act({ act: 'monitor' })}>Keep it in view</Button>}
        <Say label="Open it again" ask="Why is it back?" variant="quiet" onSay={(why) => act({ act: 'reopen', why })} />
      </>);
    case 'DISMISSED':
    case 'FAILED':
      return box(p.state === 'FAILED' ? 'The fix failed' : 'Set aside', <p>{p.history[p.history.length - 1]?.note}</p>, <Say label="Open it again" ask="Why should it be looked at again?" onSay={(why) => act({ act: 'reopen', why })} />);
    case 'BLOCKED':
    case 'ESCALATED':
      return box(STATES[p.state][0], <p>{p.history[p.history.length - 1]?.note}</p>, <><Button disabled={busy} onClick={() => act({ act: 'resume' })}>Take it up again</Button><Say label="Set aside" ask="Why is this no problem?" variant="quiet" onSay={(why) => act({ act: 'dismiss', why })} /></>);
    default:
      return box(p.plans.length ? 'Choose what to do' : 'Find out what to do', p.plans.length
        ? <p>{p.plans.length === 1 ? p.plans[0].title : `${p.plans.length} plans are below, side by side.`}</p>
        : <p>Nobody has put down a plan yet. Have agents look at the files, or write down your own below.</p>, <>
        {p.plans.length === 1 && <Button disabled={busy} onClick={() => act({ act: 'choose', plan: 0 })}>Use this plan</Button>}
        {look}
        {aside}
        <Say label="Pass it up" ask="Who has to decide, and about what?" variant="quiet" onSay={(why) => act({ act: 'escalate', why })} />
      </>);
  }
}

type Quote = { file?: string; line?: number; field?: string; value?: unknown };

function Shown({ p, demo }: { p: BusinessProblem; demo: boolean }) {
  if (!p.rows.length) return null;
  const quotes = p.rows.flatMap(({ row }) => (Array.isArray(row.evidence) ? (row.evidence as Quote[]) : []));
  const plain = p.rows.map(({ row }) => Object.entries(row).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object'));
  return (
    <section>
      <h3 className={heading}>What shows it</h3>
      {quotes.length > 0 ? (
        <div className="overflow-x-auto"><table className="w-full text-left text-[13px]">
          <thead className="text-[12px] text-muted"><tr>{['File', 'Line', 'Column', 'It says'].map((h) => <th key={h} className="py-1.5 pr-4 font-medium">{h}</th>)}</tr></thead>
          <tbody>{quotes.map((e, i) => <tr key={i} className="border-t border-line"><td className="py-1.5 pr-4">{e.file}</td><td className="num py-1.5 pr-4">{e.line}</td><td className="py-1.5 pr-4">{e.field && words(e.field)}</td><td className="py-1.5 font-mono text-[12.5px]">{String(e.value ?? '')}</td></tr>)}</tbody>
        </table></div>
      ) : (
        <ul>{plain.map((cells, i) => <li key={i} className="flex flex-wrap gap-x-5 gap-y-1 border-b border-line py-2 text-[13px]">{cells.map(([k, v]) => <span key={k}><span className="text-muted">{words(k)}</span> <span className="font-medium">{typeof v === 'number' ? money(v) : String(v)}</span></span>)}</li>)}</ul>
      )}
      <p className="mt-2 text-[12.5px] text-muted">{p.row_count > p.rows.length && `The first ${p.rows.length} of ${p.row_count}. `}Found by {solverName(p.solver)}, whose answer passed its checks. {!demo && <Link to={'/app/solve/' + p.latest.solve} className="font-semibold text-ink underline underline-offset-4">Open that check</Link>}</p>
    </section>
  );
}

const VERDICTS = { open: 'Not judged', supported: 'Holds up', rejected: 'Ruled out' } as const;

function Causes({ p, demo, act }: { p: BusinessProblem; demo: boolean; act: (a: ProblemAct) => void }) {
  const [f, setF] = useState({ text: '', because: '', against: '' });
  return (
    <section>
      <h3 className={heading}>What may have caused it</h3>
      {p.work.filter((w) => w.for === 'cause').map((w) => <p key={w.id} className="flex flex-wrap items-center gap-3 border-b border-line py-2 text-[13px]"><Status status={w.status === 'running' ? 'Agents are looking into it' : `Agents looked into it: ${w.status}`} tone={w.status === 'running' ? 'active' : undefined} /><Link to={'/app/objective/' + w.id} className="font-semibold underline underline-offset-4">See their work</Link></p>)}
      {p.causes.length === 0 && <p className="mt-2 text-[13.5px] text-muted">Nobody has put down a cause yet.</p>}
      <ul>{p.causes.map((c, i) => (
        <li key={i} className={'border-b border-line py-3 ' + (c.verdict === 'rejected' ? 'text-muted' : '')}>
          <p className="flex flex-wrap items-baseline justify-between gap-x-4"><span className={'text-[14.5px] font-semibold ' + (c.verdict === 'rejected' ? 'line-through' : '')}>{c.text}</span><span className="text-[12px] text-muted">{VERDICTS[c.verdict]}, from {by(c.by)}</span></p>
          <dl className="mt-1 grid gap-x-8 gap-y-1 text-[13px] sm:grid-cols-2"><div><dt className="text-[12px] text-muted">For it</dt><dd>{c.because}</dd></div><div><dt className="text-[12px] text-muted">Against it</dt><dd>{c.against || 'Nothing was put down'}</dd></div></dl>
          {c.judged && <p className="mt-1 text-[13px]">{c.judged}</p>}
          {!demo && <div className="mt-2 flex flex-wrap gap-2">{c.verdict !== 'supported' && <Say label="It holds up" ask="What convinced you?" onSay={(why) => act({ act: 'judge', cause: i, verdict: 'supported', why })} />}{c.verdict !== 'rejected' && <Say label="Rule it out" ask="What speaks against it?" variant="quiet" onSay={(why) => act({ act: 'judge', cause: i, verdict: 'rejected', why })} />}</div>}
        </li>
      ))}</ul>
      {!demo && (
        <details className="mt-3"><summary className="cursor-pointer text-[13px] font-semibold">Put down a cause</summary>
          <form className="mt-2 grid gap-2 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); act({ act: 'cause', ...f }); setF({ text: '', because: '', against: '' }); }}>
            {([['text', 'The cause', true], ['because', 'What speaks for it', true], ['against', 'What speaks against it, or is not known', false]] as const).map(([k, name, need]) => <label key={k} className={'text-[12.5px] font-semibold ' + (k === 'text' ? 'sm:col-span-2' : '')}>{name}<input required={need} maxLength={2000} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={input + ' mt-1 w-full'} /></label>)}
            <span><Button type="submit" size="sm">Add the cause</Button></span>
          </form>
        </details>
      )}
    </section>
  );
}

/** Which plan is best at what, among those that say. */
function bests(plans: ProblemPlan[]): Map<number, string[]> {
  const out = new Map<number, string[]>();
  const risk = { low: 0, medium: 1, high: 2 };
  const pick = (label: string, value: (p: ProblemPlan) => number | null) => {
    const given = plans.map((p, i) => [i, value(p)] as const).filter((x): x is [number, number] => x[1] !== null);
    if (given.length < 2) return;
    const best = Math.min(...given.map(([, v]) => v));
    const winners = given.filter(([, v]) => v === best);
    if (winners.length === 1) out.set(winners[0][0], [...(out.get(winners[0][0]) ?? []), label]);
  };
  pick('cheapest', (p) => p.cost);
  pick('fastest', (p) => p.days);
  pick('least risk', (p) => p.risk && risk[p.risk]);
  pick('brings most', (p) => p.gain && -p.gain);
  return out;
}

/** What agents changed outside, and the way back. */
function Changes({ p, demo, undo }: { p: BusinessProblem; demo: boolean; undo: () => void }) {
  if (!p.changes?.length) return null;
  const running = p.work.some((w) => w.for !== 'cause' && w.status === 'running');
  return (
    <div className="mt-4 rounded-[8px] border-[1.5px] border-ink p-3.5">
      <h4 className="text-[14px] font-semibold">What agents changed outside{p.most && `, with ${p.moved ?? '0'} of at most ${p.most} moved`}</h4>
      <ol className="mt-1.5">{p.changes.map((c, i) => (
        <li key={i} className="border-t border-line py-2 text-[13px]">
          <code className="block text-[12px] break-words">{c.call}</code>
          <span className="text-muted">{ago(c.at)}. {c.certain ? <>It answered: <span className="break-words">{c.answer.slice(0, 200)}</span></> : <b className="text-ember">No answer came, so look whether it happened.</b>}</span>
        </li>))}</ol>
      {!demo && !CLOSED.includes(p.state) && <div className="mt-2"><Button size="sm" variant="outline" disabled={running || (p.level ?? 0) < 3} onClick={undo}>Have an agent put these back</Button><p className="mt-1.5 text-[12.5px] text-muted">{(p.level ?? 0) < 3 ? <NotAllowed /> : 'You approve each step first. Some things cannot be taken back, such as a mail that was sent.'}</p></div>}
    </div>
  );
}

const NotAllowed = () => <>Agents may not change anything in this department. You set that under <Link to="/app/rules" className="font-semibold underline underline-offset-2">Rules</Link>.</>;

/** Approving, with the most money the plan may move. */
function Approve({ busy, act }: { busy: boolean; act: (a: ProblemAct) => void }) {
  const [most, setMost] = useState('');
  if (!useDecides()) return <p className="text-[13px]">A manager or an admin approves this.</p>;
  return (
    <form className="flex flex-wrap items-end gap-2.5" onSubmit={(e) => { e.preventDefault(); act({ act: 'approve', ...(most.trim() && { most: most.trim() }) }); }}>
      <label className="text-[12.5px] font-semibold">Agents may move at most this much money<input inputMode="decimal" pattern="[0-9]+([.][0-9]+)?" title="A plain number, such as 500 or 99.95" placeholder="no limit" value={most} onChange={(e) => setMost(e.target.value)} className={input + ' mt-1 block w-44 font-normal'} /></label>
      <Button type="submit" disabled={busy} className="border-ink"><Check size={14} /> Approve</Button>
    </form>
  );
}

/** When it is due, in words. */
export function dueIn(due: string, today = new Date()): { text: string; late: boolean } {
  const days = Math.round((Date.parse(due) - Date.UTC(today.getFullYear(), today.getMonth(), today.getDate())) / 86_400_000);
  if (days < 0) return { text: days === -1 ? 'due yesterday' : `${-days} days overdue`, late: true };
  return { text: days === 0 ? 'due today' : days === 1 ? 'due tomorrow' : days <= 30 ? `due in ${days} days` : `due ${due}`, late: false };
}

function Plans({ p, demo, act, undo }: { p: BusinessProblem; demo: boolean; act: (a: ProblemAct) => void; undo: () => void }) {
  const empty = { title: '', cost: '', gain: '', days: '', risk: '', reversible: '', note: '', solve: '' };
  const solves = useRemote(() => (demo ? Promise.resolve([]) : listSolves()), 0, p.id);
  const [f, setF] = useState(empty);
  const best = bests(p.plans);
  const can = !demo && !p.merged_into && !['AWAITING_APPROVAL', 'EXECUTING', 'VERIFYING', 'RESOLVED', 'MONITORING', 'DISMISSED', 'FAILED', 'BLOCKED', 'ESCALATED'].includes(p.state);
  const number = (s: string) => (s === '' ? null : Number(s));
  const cell = 'py-2.5 pr-4 align-top';
  return (
    <section>
      <h3 className={heading}>What could be done</h3>
      <div className="overflow-x-auto"><table className="w-full min-w-[40rem] text-left text-[13px]">
        <thead className="text-[12px] text-muted"><tr>{['Plan', 'Costs', 'Brings', 'Days', 'Risk', 'Can be undone', ''].map((h) => <th key={h} className="py-1.5 pr-4 font-medium">{h}</th>)}</tr></thead>
        <tbody>
          {p.plans.map((plan, i) => (
            <tr key={i} className={'border-t border-line ' + (p.chosen === i ? 'bg-lilac-wash' : '')}>
              <td className={cell + ' max-w-[26rem]'}><span className="text-[14px] font-semibold">{plan.title}</span>{best.get(i)?.map((b) => <span key={b} className="ml-2 rounded-[4px] border border-ink bg-pop px-1 text-[11px] font-semibold text-pop-ink">{b}</span>)}<span className="block text-[12px] text-muted">{plan.note && plan.note + ' '}From {by(plan.by)}{plan.solve && <>, <Link className="underline underline-offset-2" to={'/app/solve/' + plan.solve}>worked out here</Link></>}</span></td>
              <td className={cell + ' num'}>{plan.cost === null ? '–' : money(plan.cost)}</td><td className={cell + ' num'}>{plan.gain === null ? '–' : money(plan.gain)}</td><td className={cell + ' num'}>{plan.days ?? '–'}</td><td className={cell}>{plan.risk ?? '–'}</td><td className={cell}>{plan.reversible === null ? '–' : plan.reversible ? 'yes' : 'no'}</td>
              <td className={cell + ' text-right'}>{p.chosen === i ? <span className="font-semibold">Chosen</span> : can && <Button size="sm" variant="outline" onClick={() => act({ act: 'choose', plan: i })}>Use this</Button>}</td>
            </tr>
          ))}
          <tr className="border-t border-line text-ink-2"><td className={cell}>Do nothing</td><td className={cell + ' num'}>0</td><td className={cell} colSpan={5}>{p.amount ? `${money(p.amount)} ${p.certainty === 'opportunity' ? 'is left on the table' : 'stays at stake'}` : 'It stays as it is'}</td></tr>
        </tbody>
      </table></div>
      {p.work.filter((w) => w.for === 'plan' || w.for === 'undo').map((w) => <p key={w.id} className="flex flex-wrap items-center gap-3 border-b border-line py-2 text-[13px]"><Status status={w.for === 'undo' ? (w.status === 'running' ? 'An agent is putting the changes back' : `An agent put changes back: ${w.status}`) : w.status === 'running' ? 'An agent is carrying out the plan' : `An agent worked on the plan: ${w.status}`} tone={w.status === 'running' ? 'active' : undefined} /><Link to={'/app/objective/' + w.id} className="font-semibold underline underline-offset-4">See their work</Link></p>)}
      <Changes p={p} demo={demo} undo={undo} />
      {p.then && can && <p className="mt-3 text-[13px]"><Link className="font-semibold underline underline-offset-4" to={'/app/solve?solver=' + p.then}>Work out ways with {solverName(p.then)}</Link>, then put the answer down here as a plan.</p>}
      {!demo && (
        <details className="mt-3"><summary className="cursor-pointer text-[13px] font-semibold">Put down another plan</summary>
          <form className="mt-2 grid gap-2 sm:grid-cols-5" onSubmit={(e) => { e.preventDefault(); act({ act: 'plan', plan: { title: f.title, note: f.note, solve: f.solve || null, cost: number(f.cost), gain: number(f.gain), days: number(f.days), risk: f.risk || null, reversible: f.reversible === '' ? null : f.reversible === 'yes' } }); setF(empty); }}>
            <label className="text-[12.5px] font-semibold sm:col-span-5">What to do<input required maxLength={2000} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} className={input + ' mt-1 w-full'} /></label>
            {([['cost', 'Costs'], ['gain', 'Brings'], ['days', 'Days']] as const).map(([k, name]) => <label key={k} className="text-[12.5px] font-semibold">{name}<input type="number" min="0" step="any" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={input + ' mt-1 w-full'} /></label>)}
            <label className="text-[12.5px] font-semibold">Risk<select value={f.risk} onChange={(e) => setF({ ...f, risk: e.target.value })} className={input + ' mt-1 w-full'}><option value="">not known</option><option>low</option><option>medium</option><option>high</option></select></label>
            <label className="text-[12.5px] font-semibold">Can be undone<select value={f.reversible} onChange={(e) => setF({ ...f, reversible: e.target.value })} className={input + ' mt-1 w-full'}><option value="">not known</option><option>yes</option><option>no</option></select></label>
            <label className="text-[12.5px] font-semibold sm:col-span-5">Why this helps<input maxLength={2000} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} className={input + ' mt-1 w-full'} /></label>
            <label className="text-[12.5px] font-semibold sm:col-span-5">The solve that worked it out<select value={f.solve} onChange={(e) => setF({ ...f, solve: e.target.value })} className={input + ' mt-1 w-full'}><option value="">none</option>{(solves.state === 'ready' ? solves.data : []).filter((s) => s.status === 'solved').map((s) => <option key={s.id} value={s.id}>{solverName(s.solver)}, {ago(s.created_at)}{s.objective && `: ${s.objective}`}</option>)}</select></label>
            <span><Button type="submit" size="sm">Add the plan</Button></span>
          </form>
        </details>
      )}
    </section>
  );
}

const GAINS: Record<GainKind, string> = { saved: 'Money saved', recovered: 'Money that came back', earned: 'Money earned', hours: 'Hours saved', spent: 'What the fix cost' };

function Gains({ p, demo, act }: { p: BusinessProblem; demo: boolean; act: (a: ProblemAct) => void }) {
  const [f, setF] = useState(() => ({ kind: 'saved', amount: '', measured: '', from: p.proof!.at.slice(0, 10), until: new Date().toISOString().slice(0, 10) }));
  const field = (k: keyof typeof f) => ({ required: true, value: f[k], onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value }), className: input + ' mt-1 w-full' });
  return (
    <section>
      <h3 className={heading}>What it brought</h3>
      <ul>{p.gains.map((g, i) => <li key={i} className="flex flex-wrap items-baseline justify-between gap-x-6 border-b border-line py-2 text-[13.5px]"><span><b className="font-semibold">{GAINS[g.kind]}</b> from {g.from} to {g.until}<span className="block text-[12.5px] text-muted">{g.measured}</span></span><span className="num text-[15px] font-semibold">{money(g.amount)}</span></li>)}</ul>
      {!p.gains.length && <p className="mt-2 text-[13.5px] text-muted">Nobody has measured it yet. The amount at stake is no proof of a gain.</p>}
      {!demo && (
        <details className="mt-3"><summary className="cursor-pointer text-[13px] font-semibold">Write down what it brought</summary>
          <form className="mt-2 grid gap-2 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); act({ act: 'gain', ...f, amount: Number(f.amount) }); setF({ ...f, amount: '', measured: '' }); }}>
            <label className="text-[12.5px] font-semibold">What<select {...field('kind')}>{Object.entries(GAINS).map(([k, name]) => <option key={k} value={k}>{name}</option>)}</select></label>
            <label className="text-[12.5px] font-semibold">How much<input type="number" min="0.01" step="any" {...field('amount')} /></label>
            <label className="text-[12.5px] font-semibold">From<input type="date" {...field('from')} /></label>
            <label className="text-[12.5px] font-semibold">Until<input type="date" {...field('until')} /></label>
            <label className="text-[12.5px] font-semibold sm:col-span-4">How it was measured, and against what<input maxLength={2000} {...field('measured')} placeholder="Bank statement of June, against the same month last year" /></label>
            <span><Button type="submit" size="sm">Write it down</Button></span>
          </form>
        </details>
      )}
    </section>
  );
}

function Notes({ p, demo, act }: { p: BusinessProblem; demo: boolean; act: (a: ProblemAct) => void }) {
  if (demo && !p.evidence.length) return null;
  return (
    <section>
      <h3 className={heading}>Notes and later checks</h3>
      <ul>{p.evidence.map((e, i) => <li key={i} className="grid gap-x-4 border-b border-line py-2 text-[13.5px] sm:grid-cols-[7.5rem_1fr]"><span className="text-[12px] font-semibold text-muted">{e.supports ? 'Speaks for it' : 'Speaks against it'}</span><span>{e.text} <span className="text-[12px] text-muted">{by(e.by)}, {ago(e.at)}</span> {e.solve && !demo && <Link to={'/app/solve/' + e.solve} className="text-[12px] font-semibold underline underline-offset-4">See that check</Link>}</span></li>)}</ul>
      {!demo && <div className="mt-3 flex flex-wrap gap-2"><Say label="Add a note" ask="What do you know about it?" onSay={(text) => act({ act: 'note', text })} /><Say label="Add what speaks against it" ask="What speaks against it?" variant="quiet" onSay={(text) => act({ act: 'note', text, supports: false })} /></div>}
    </section>
  );
}

function Facts({ p, demo, act }: { p: BusinessProblem; demo: boolean; act: (a: ProblemAct) => void }) {
  const [owner, setOwner] = useState(p.owner);
  const closed = CLOSED.includes(p.state);
  return (
    <section>
      <h3 className={heading}>About it</h3>
      <dl className="mt-2 grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-2">
        <dt className="pt-1.5 text-muted">Who takes it</dt>
        <dd>{demo || closed ? p.owner || 'Nobody yet' : <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); act({ act: 'triage', owner }); }}><input value={owner} maxLength={80} onChange={(e) => setOwner(e.target.value)} aria-label="Who takes it" placeholder="Nobody yet" className={input + ' h-8 w-full min-w-0'} />{owner !== p.owner && <Button type="submit" size="sm" className="h-8">Save</Button>}</form>}</dd>
        <dt className="pt-1.5 text-muted">How bad</dt>
        <dd>{demo || closed ? p.severity : <select value={p.severity} aria-label="How bad" onChange={(e) => act({ act: 'triage', severity: e.target.value })} className={input + ' h-8'}>{Object.keys(RANK).map((s) => <option key={s}>{s}</option>)}</select>}</dd>
        {p.due && <><dt className="text-muted">Due</dt><dd>{p.due}{!CLOSED.includes(p.state) && dueIn(p.due).late && <b className="ml-2 text-ember">{dueIn(p.due).text}</b>}</dd></>}
        <dt className="text-muted">Gone when</dt><dd>{p.criterion}</dd>
        <dt className="text-muted">First found</dt><dd>{new Date(p.first.at).toLocaleDateString()}{p.times > 1 && `, and ${p.times - 1} more ${p.times === 2 ? 'time' : 'times'}`}</dd>
        <dt className="text-muted">Data from</dt><dd>{ago(p.latest.at)}</dd>
        {p.entities.map((e) => <div key={e.type + e.name} className="contents"><dt className="text-muted">{e.type}</dt><dd className="font-medium break-words">{e.name}</dd></div>)}
      </dl>
    </section>
  );
}

function Others({ name, list, merge }: { name: string; list: ProblemShort[]; merge?: (into: string) => void }) {
  return (
    <section>
      <h3 className={heading}>{name}</h3>
      <ul>{list.map((o) => (
        <li key={o.id} className="border-b border-line py-2">
          <Link to={'/app/problems/' + o.id} className="font-medium hover:text-brand">{o.title}</Link>
          <span className="mt-0.5 flex items-center justify-between gap-2"><Status status={STATES[o.state][0]} tone={STATES[o.state][1]} />{merge && <button type="button" className="text-[12px] underline underline-offset-4" onClick={() => window.confirm('Is this the same problem? This one is then closed, and the other one stays.') && merge(o.id)}>It is the same</button>}</span>
        </li>
      ))}</ul>
    </section>
  );
}

/** On a finished solve that found problems: takes them in, so that they are followed until they are gone. */
export function TakeIn({ solve, count }: { solve: string; count: number }) {
  const [done, setDone] = useState<Awaited<ReturnType<typeof trackProblems>> | null>(null);
  const [error, setError] = useState('');
  return (
    <section className="rounded-[10px] border-2 border-ink bg-lilac-wash p-4">
      <h3 className="serif text-[19px]">{count ? `${count} ${count === 1 ? 'problem' : 'problems'} to deal with` : 'It found no problems'}</h3>
      {done ? (
        <p role="status" className="mt-1 text-[13.5px]">{[done.new && `${done.new} new`, done.again && `${done.again} known already`, done.reopened && `${done.reopened} back again`, done.resolved && `${done.resolved} proved gone`].filter(Boolean).join(', ') || 'Nothing changed'}. <Link to="/app/problems" className="font-semibold underline underline-offset-4">Open the problems</Link></p>
      ) : (
        <><p className="mt-1 max-w-[70ch] text-[13.5px]">{count ? 'Take them in to follow each one until it is proved gone. ' : ''}Problems you follow already are compared with this result.</p>
          <div className="mt-3"><Button size="sm" onClick={() => trackProblems(solve).then(setDone, (e) => setError(message(e)))}>{count ? 'Follow these problems' : 'Compare with the problems I follow'}</Button></div></>
      )}
      <Wrong text={error} />
    </section>
  );
}
