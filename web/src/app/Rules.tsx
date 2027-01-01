/** Rules about calls to connected services: which run at once, which wait for a person and which are refused. */
import { Plus, TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, DemoNote, Empty } from '../components/ui';
import { createRule, editRule, getAutonomy, listIntegrations, listRules, setAutonomy, type Autonomy, type PendingApproval, type Rule, type RuleEffect, type RuleLimit } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useOrg } from './data';
import { Page, Remote } from './Pages';
import { input } from './SolveFields';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const card = 'rounded-[10px] border-2 border-ink bg-surface';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Kind = 'any' | 'text' | 'number' | 'yes' | 'no' | 'most';
type Row = { argument: string; kind: Kind; value: string; kinds: Kind[]; own?: boolean };
const KINDS: Record<Kind, string> = { any: 'can be anything', text: 'is exactly', number: 'is the number', yes: 'is yes', no: 'is no', most: 'is at most' };
/** The most limits one rule can have. */
const MOST = 10;

/** The arguments of a call as rows, with those inside others written as `body.amount`. */
function rowsOf(value: unknown, at = ''): Row[] {
  if (value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length) return Object.entries(value).flatMap(([k, v]) => rowsOf(v, at ? `${at}.${k}` : k));
  if (typeof value === 'string') return [{ argument: at, kind: 'text', value, kinds: /^\d+(\.\d+)?$/.test(value) ? ['text', 'most', 'any'] : ['text', 'any'] }];
  if (typeof value === 'number') return [{ argument: at, kind: 'number', value: String(value), kinds: ['number', 'most', 'any'] }];
  if (typeof value === 'boolean') return [{ argument: at, kind: value ? 'yes' : 'no', value: '', kinds: [value ? 'yes' : 'no', 'any'] }];
  return at ? [{ argument: at, kind: 'any', value: '', kinds: ['any'] }] : [];
}

function limitOf({ argument, kind, value }: Row): RuleLimit | null {
  if (kind === 'any' || !argument.trim()) return null;
  const name = argument.trim();
  if (kind === 'most') return { argument: name, most: value.trim() };
  if (kind === 'number') {
    if (!/^-?\d+(\.\d+)?$/.test(value.trim())) throw new Error(`${name} needs a plain number, such as 500 or 99.95.`);
    return { argument: name, equal: Number(value) };
  }
  return { argument: name, equal: kind === 'text' ? value : kind === 'yes' };
}

const EFFECTS: [RuleEffect, string, string][] = [
  ['allow', 'Let it run', 'The call no longer waits.'],
  ['ask', 'Ask every time', 'It waits for a person, even if another rule lets it run.'],
  ['refuse', 'Refuse it', 'It never runs, whatever the other rules say.'],
];

/** One rule, written from an approved call or from nothing. */
function RuleForm({ service, tool, start, approval, onDone, children }: { service: string; tool: string; start: Row[]; approval?: string; onDone: () => void; children?: React.ReactNode }) {
  const [effect, setEffect] = useState<RuleEffect>('allow');
  const [rows, setRows] = useState(() => start.map((r, i) => (i < MOST ? r : { ...r, kind: 'any' as Kind })));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const change = (i: number, to: Partial<Row>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...to } : r)));
  const loose = rows.filter((r) => r.kind === 'any' && r.argument).map((r) => r.argument);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await createRule({ service, tool, effect, limits: rows.map(limitOf).filter((l) => l !== null), approval_id: approval });
      onDone();
    } catch (why) {
      setError(message(why));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className={card + ' p-4 sm:p-5'}>
      <p className="text-[13px] text-muted">Calls to</p>
      <p className="serif text-[21px] leading-tight">{service}.{tool}</p>
      {!approval && (
        <fieldset className="mt-4 grid gap-2 sm:grid-cols-3">
          <legend className="sr-only">What happens to these calls</legend>
          {EFFECTS.map(([value, name, about]) => (
            <label key={value} className={'cursor-pointer rounded-[8px] border-[1.5px] border-ink p-3 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand ' + (effect === value ? 'bg-pop text-pop-ink' : 'bg-paper')}>
              <input type="radio" name="effect" className="sr-only" checked={effect === value} onChange={() => setEffect(value)} />
              <b className="block font-semibold">{name}</b><span className="text-[12.5px]">{about}</span>
            </label>
          ))}
        </fieldset>
      )}
      {rows.length > 0 && <h3 className="mt-5 text-[13px] font-semibold">When</h3>}
      <ul className="mt-1.5 space-y-2">
        {rows.map((r, i) => (
          <li key={i} className="grid items-center gap-2 sm:grid-cols-[13rem_11rem_1fr]">
            {r.own ? <input aria-label="Argument" value={r.argument} onChange={(e) => change(i, { argument: e.target.value })} maxLength={200} placeholder="argument, such as body.amount" className={input + ' font-mono text-[12.5px]'} /> : <span className="font-mono text-[12.5px] break-all">{r.argument}</span>}
            <select aria-label={`Limit on ${r.argument || 'the argument'}`} value={r.kind} onChange={(e) => change(i, { kind: e.target.value as Kind })} className={input} disabled={r.kinds.length === 1}>{r.kinds.map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}</select>
            {['text', 'number', 'most'].includes(r.kind) && <input aria-label={`Value for ${r.argument || 'the argument'}`} value={r.value} onChange={(e) => change(i, { value: e.target.value })} inputMode={r.kind === 'text' ? 'text' : 'decimal'} required={r.kind !== 'text'} className={input + ' w-full'} />}
          </li>
        ))}
      </ul>
      {!approval && rows.length < MOST && <Button size="sm" variant="ghost" className="mt-2" onClick={() => setRows([...rows, { argument: '', kind: 'text', value: '', kinds: ['text', 'number', 'most', 'yes', 'no'], own: true }])}><Plus size={13} /> Add a limit</Button>}
      {effect === 'allow' && (loose.length > 0 || rows.length === 0) && (
        <p role="status" className="mt-4 flex gap-2 rounded-[6px] border-[1.5px] border-ink bg-pop px-3 py-2 text-[13px] text-pop-ink">
          <TriangleAlert size={15} className="mt-0.5 shrink-0" />
          <span>{rows.length === 0 ? 'With no limits, every call to this tool runs without asking.' : `Calls run without asking whatever ${loose.join(', ')} ${loose.length === 1 ? 'is' : 'are'}.`}</span>
        </p>
      )}
      {error && <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
      <div className="mt-4 flex flex-wrap gap-2"><Button type="submit" disabled={busy}>Save the rule</Button>{children}</div>
    </form>
  );
}

/** Shown right after somebody approved a call to a connected service. */
export function OfferRule({ approval, onDone }: { approval: PendingApproval & { call: [string, string, unknown] }; onDone: () => void }) {
  const [service, tool, args] = approval.call;
  const [saved, setSaved] = useState(false);
  return (
    <Page>
      <h2 className="serif text-[26px] leading-tight">{saved ? 'The rule is saved.' : 'Approved. Always allow calls like this one?'}</h2>
      <p className="mt-1 max-w-[62ch] text-[14px] text-ink-2">{saved ? <>It counts from the next call on. You can switch it off under <Link to="/app/rules" className="font-semibold underline">Rules</Link>.</> : 'Choose what a call must look like to run without waiting for you. Anything that differs still waits.'}</p>
      <div className="mt-5 max-w-3xl">
        {saved ? <Button onClick={onDone}>Back to the inbox</Button> : <RuleForm service={service} tool={tool} start={rowsOf(args)} approval={approval.id} onDone={() => setSaved(true)}><Button variant="quiet" onClick={onDone}>No, keep asking</Button></RuleForm>}
      </div>
    </Page>
  );
}

const DEMO: Rule[] = [
  { id: 'd1', service: 'quickbooks', tool: 'create_invoice', effect: 'allow', sentence: 'Allow quickbooks.create_invoice when customer is "Bell Farm Co-op" and amount is at most 500', enabled: true, changed: false, arguments: ['customer*', 'amount*', 'memo'], now: ['customer*', 'amount*', 'memo'], made_by: 'operator', made_at: '2026-12-08T09:12:00Z', uses: 41, last_used_at: '2026-12-29T08:03:00Z' },
  { id: 'd2', service: 'quickbooks', tool: 'delete_invoice', effect: 'refuse', sentence: 'Refuse quickbooks.delete_invoice with any arguments', enabled: true, changed: false, arguments: ['id*'], now: ['id*'], made_by: 'operator', made_at: '2026-12-08T09:20:00Z', uses: 2, last_used_at: '2026-12-19T15:41:00Z' },
  { id: 'd3', service: 'calendar', tool: 'add_event', effect: 'allow', sentence: 'Allow calendar.add_event when calendar is "service visits"', enabled: true, changed: true, arguments: ['calendar*', 'title*', 'start*'], now: ['calendar*', 'title*', 'start*', 'invite_guests'], made_by: 'operator', made_at: '2026-12-11T13:05:00Z', uses: 17, last_used_at: '2026-12-22T10:30:00Z' },
];

function One({ rule, act }: { rule: Rule; act: (set: 'on' | 'off' | 'confirm') => void }) {
  const added = rule.now?.filter((a) => !rule.arguments.includes(a)) ?? [];
  const gone = rule.now ? rule.arguments.filter((a) => !rule.now!.includes(a)) : [];
  const rests = rule.effect === 'allow' && rule.changed;
  return (
    <li className="border-b-[1.5px] border-ink px-4 py-4 last:border-0">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 grow basis-80">
          <p className={'text-[15px] font-semibold break-words ' + (rule.enabled ? '' : 'text-muted line-through decoration-1')}>{rule.sentence}.</p>
          <p className="mt-0.5 text-[12.5px] text-muted">{rule.uses === 0 ? 'Not used yet' : `Used ${rule.uses.toLocaleString('en-US')} ${rule.uses === 1 ? 'time' : 'times'}, last ${ago(rule.last_used_at!)}`}. Made by the {rule.made_by} {ago(rule.made_at)}{rule.approval_id ? ', from a call they approved' : ''}.</p>
        </div>
        <button type="button" role="switch" aria-checked={rule.enabled} aria-label={`Rule: ${rule.sentence}`} onClick={() => act(rule.enabled ? 'off' : 'on')} className={'flex h-7 w-[4.25rem] shrink-0 items-center justify-between rounded-full border-[1.5px] border-ink px-1 text-[12px] font-semibold ' + (rule.enabled ? 'flex-row-reverse bg-brand text-brand-ink' : 'bg-paper')}>
          <span aria-hidden className={'size-5 rounded-full border-[1.5px] border-ink ' + (rule.enabled ? 'bg-pop' : 'bg-surface')} /><span className="px-1.5">{rule.enabled ? 'On' : 'Off'}</span>
        </button>
      </div>
      {rule.enabled && rule.now === null && <p className="mt-2 text-[13px]">{rule.service} is not connected, or no longer has this tool.</p>}
      {rule.enabled && rests && (
        <div className="mt-3 rounded-[6px] border-[1.5px] border-ink bg-pop px-3 py-2.5 text-[13px] text-pop-ink">
          <p className="flex gap-2"><TriangleAlert size={15} className="mt-0.5 shrink-0" /><span>{rule.service} changed this tool, so the rule rests and its calls wait for you. {[added.length && `New: ${added.join(', ')}.`, gone.length && `Gone: ${gone.join(', ')}.`].filter(Boolean).join(' ') || 'Its arguments have the same names, and something else about it is different.'}</span></p>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => act('confirm')}>The rule still fits</Button>
        </div>
      )}
    </li>
  );
}

function Write({ onDone }: { onDone: () => void }) {
  const services = useRemote(listIntegrations);
  const [picked, setPicked] = useState('');
  return (
    <Remote r={services}>
      {(all) => {
        const tools = all.flatMap((s) => s.tools.map((t) => ({ key: `${s.name}.${t.name}`, service: s.name, ...t })));
        const tool = tools.find((t) => t.key === picked);
        if (!tools.length) return <p className="text-[13.5px]">No service is connected yet. <Link to="/app/connections" className="font-semibold underline">Connect one</Link> first.</p>;
        return (
          <div className="space-y-3">
            <label className="block text-[13px]">Which tool<select value={picked} onChange={(e) => setPicked(e.target.value)} className={input + ' mt-1 block w-full max-w-md'}><option value="">Choose one</option>{tools.map((t) => <option key={t.key}>{t.key}</option>)}</select></label>
            {tool && <p className="max-w-[70ch] text-[12.5px] text-muted">{tool.description} {tool.arguments.length > 0 && <>It takes <span className="font-mono">{tool.arguments.map((a) => a.replace('*', '')).join(', ')}</span>.</>}</p>}
            {tool && <RuleForm key={picked} service={tool.service} tool={tool.name} start={[]} onDone={onDone}><Button variant="quiet" onClick={onDone}>Cancel</Button></RuleForm>}
          </div>
        );
      }}
    </Remote>
  );
}

const LEVELS = ['Nothing', 'Look for causes', 'Also write plans', 'Carry out plans, asking you each time', 'Carry out plans within your rules'];

/** How far agents may go with the problems of each department. */
function Levels({ demo }: { demo: boolean }) {
  const now = useRemote<Autonomy>(() => (demo ? Promise.resolve({ other: 3, departments: { Finance: 2 } }) : getAutonomy()), 0, String(demo));
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const put = async (to: Autonomy) => {
    setError('');
    try {
      await setAutonomy(to);
    } catch (e) {
      setError(message(e));
    }
    if (now.state === 'ready') now.refresh();
  };
  return (
    <section className="mt-9">
      <h2 className={heading}>How far agents may go</h2>
      <p className="mt-2 max-w-[64ch] text-[13.5px] text-ink-2">This is about the problems you follow. Agents only carry out a plan you approved, and a new level counts from their next step on.</p>
      <Remote r={now}>{(a) => {
        const row = (label: string, level: number, change: (n: number) => void, remove?: () => void) => (
          <li key={label} className="grid items-center gap-2 border-b border-line py-2.5 sm:grid-cols-[12rem_minmax(0,1fr)_5rem]">
            <span className="text-[14px] font-semibold">{label}</span>
            <select aria-label={`How far agents may go in ${label}`} disabled={demo} value={level} onChange={(e) => change(Number(e.target.value))} className={input + ' w-full'}>{LEVELS.map((l, n) => <option key={l} value={n}>{l}</option>)}</select>
            {remove && !demo && <Button size="sm" variant="quiet" aria-label={`Remove ${label}`} onClick={remove}>Remove</Button>}
          </li>);
        return <>
          <ul className="mt-2">
            {Object.entries(a.departments).map(([d, level]) => row(d, level, (n) => put({ ...a, departments: { ...a.departments, [d]: n } }), () => put({ ...a, departments: Object.fromEntries(Object.entries(a.departments).filter(([k]) => k !== d)) })))}
            {row(Object.keys(a.departments).length ? 'All others' : 'All departments', a.other, (n) => put({ ...a, other: n }))}
          </ul>
          {!demo && <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); void put({ ...a, departments: { ...a.departments, [name.trim()]: Math.min(a.other, 2) } }); setName(''); }}>
            <label className="text-[12.5px] font-semibold">A department with its own level<input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="Finance" className={input + ' mt-1 block w-56 font-normal'} /></label><Button type="submit" size="sm" variant="outline" className="h-9">Add</Button>
          </form>}
        </>;
      }}</Remote>
      {error && <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
    </section>
  );
}

export function Rules() {
  const demo = useOrg().org === 'demo';
  const [sample, setSample] = useState(DEMO);
  const live = useRemote(() => (demo ? Promise.resolve(sample) : listRules()), demo ? 0 : 5000, demo ? JSON.stringify(sample) : 'local');
  const [writing, setWriting] = useState(false);
  const [error, setError] = useState('');
  const act = async (id: string, set: 'on' | 'off' | 'confirm') => {
    if (demo) return setSample(sample.map((r) => (r.id !== id ? r : set === 'confirm' ? { ...r, changed: false, arguments: r.now ?? [] } : { ...r, enabled: set === 'on' })));
    setError('');
    try {
      await editRule(id, set);
      if (live.state === 'ready') live.refresh();
    } catch (e) {
      setError(message(e));
    }
  };
  return (
    <Page>
      <p className="max-w-[64ch] text-[14.5px]">Calls to connected services wait for you unless a rule lets them run. When rules disagree, refusing wins, then asking. No rule gives an agent more than it was granted.</p>
      {demo ? <DemoNote className="mt-3">Invented rules. Changes here are not saved</DemoNote> : (
        <section className="mt-6">
          {writing ? <><h2 className={heading}>Write a rule</h2><div className="mt-4 max-w-3xl"><Write onDone={() => { setWriting(false); if (live.state === 'ready') live.refresh(); }} /></div></> : <Button onClick={() => setWriting(true)}><Plus size={15} /> Write a rule</Button>}
        </section>
      )}
      {error && <p role="alert" className="mt-4 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
      <Levels demo={demo} />
      <section className="mt-9 pb-10">
        <h2 className={heading}>Rules</h2>
        <Remote r={live}>
          {(rules) => rules.length === 0 ? <div className="mt-4"><Empty title="There are no rules yet.">After you approve a call to a connected service, the inbox offers to let calls like it through from then on.</Empty></div> : <ul className={card + ' mt-4 overflow-hidden'}>{rules.map((r) => <One key={r.id} rule={r} act={(set) => act(r.id, set)} />)}</ul>}
        </Remote>
      </section>
    </Page>
  );
}
