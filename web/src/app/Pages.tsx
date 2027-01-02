import { ArrowRight, CalendarDays, Columns3, List, Network, Paperclip, Pause, Play, Square, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Button, DemoNote, Empty, ErrorState, Loading, Status } from '../components/ui';
import { cancelObjective, createAutomation, createNote, createObjective, decideApproval, pauseObjective, deleteAutomation, deleteNote, getSecurity, getSystem, listAutomations, listNotes, listPackages, listPendingApprovals, listWorkspaces, toggleAutomation, type PendingApproval } from '../lib/api';
import { useLocalState, useRemote } from '../lib/hooks';
import { agentsOf, ago, every, releaseDemo, span, useDecides, useOrg, useRuns, useWork, type Row } from './data';
import { Watches } from './Watches';
import { TOOL_NAMES, approvalAsk, approvalTitle } from './swarm';
import { ARTIFACTS, PROJECTS, REQUESTS, SUGGESTED, WORK, type DemoRequest, type WorkState } from './demo';
import { OfferRule } from './Rules';

export function Page({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return <div className={'mx-auto p-4 sm:p-6 ' + (wide ? 'max-w-[1400px]' : 'max-w-5xl')}>{children}</div>;
}

export function Remote<T>({ r, children, label }: { r: ReturnType<typeof useRemote<T>>; children: (data: T, refresh: () => void) => React.ReactNode; label?: string }) {
  if (r.state === 'loading') return <Loading label={label} />;
  if (r.state === 'error') return <ErrorState error={r.error} retry={r.retry} />;
  return <>{children(r.data, r.refresh)}</>;
}

export function Seg<T extends string>({ value, onChange, options, label }: { value: T; onChange: (v: T) => void; options: readonly (T | [T, React.ReactNode])[]; label: string }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex overflow-hidden rounded-[6px] border-[1.5px] border-ink bg-surface">
      {options.map((o) => {
        const [v, content] = Array.isArray(o) ? o : [o, o];
        return (
          <button key={v} role="tab" type="button" aria-selected={v === value} aria-label={v} onClick={() => onChange(v)} className={'flex h-8 items-center gap-1.5 px-2.5 text-[12.5px] font-medium ' + (v === value ? 'bg-brand text-brand-ink' : 'text-ink-2 hover:bg-lilac-wash')}>
            {content}
          </button>
        );
      })}
    </div>
  );
}

/** Bytes as base64, in pieces small enough to spread into one call. */
export function base64(bytes: Uint8Array) {
  let text = '';
  for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(text);
}

const input = 'h-9 rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 text-[13px] outline-none placeholder:text-muted';

/* ───────────────────────── Home ───────────────────────── */

const MODES = [
  ['Assist', 'Agents propose each step and wait. Nothing runs without you.'],
  ['Collaborate', 'You approve the plan. Agents then work, and stop before anything sensitive.'],
  ['Autonomous', 'Agents work to the end inside your permissions and budget. Sensitive actions still ask.'],
  ['Recurring', 'Runs on a schedule as an automation. Each run has its own budget.'],
] as const;

function Composer() {
  const { org } = useOrg();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get('objective') ?? '');
  const [mode, setMode] = useLocalState<(typeof MODES)[number][0]>('mycel-mode', 'Collaborate');
  const [budget, setBudget] = useLocalState('mycel-budget', 10);
  const [model, setModel] = useState('Server default');
  const [interval, setInterval_] = useState(86400);
  const [files, setFiles] = useState<File[]>([]);
  const [limit, setLimit] = useState('');
  const [minutes, setMinutes] = useState('');
  const [resources, setResources] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showFailure, setShowFailure] = useState(false);
  const [project, setProject] = useState(params.get('project') ?? '');
  const projects = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listWorkspaces().then((ws) => [...new Set(ws.flatMap((w) => (w.project ? [w.project] : [])))].sort())), 0, org);
  const area = useRef<HTMLTextAreaElement>(null);
  // In the demonstration these are sample connections. On a server they are the tools an agent can be given.
  const conns = useRemote(() => (org === 'demo' ? Promise.resolve(['GitHub', 'Sentry', 'Slack', 'Postgres', 'Search Console']) : getSecurity().then((sec) => sec.tools)), 0, org);
  // Only names the server really has count as turned off, whatever was ticked in the demonstration.
  const off = org === 'local' && conns.state === 'ready' ? resources.filter((c) => conns.data.includes(c)) : [];
  const agents = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listPackages().then((all) => all.filter((p) => p.kind === 'agent' && !p.missing))), 0, org);
  const [agent, setAgent] = useState('');
  const chosen = agents.state === 'ready' ? agents.data.find((a) => a.name === agent) : undefined;
  const models = useRemote(() => (org === 'demo' ? Promise.resolve([]) : getSystem().then((sys) => sys.models)), 0, org);

  useEffect(() => {
    if (params.get('new') || params.get('objective') || params.get('project')) {
      area.current?.focus();
      setParams({}, { replace: true });
    }
  }, [params, setParams]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const objective = text.trim();
    if (!objective) return;
    if (org === 'demo') return navigate('/app/objective/demo');
    setBusy(true);
    setError(null);
    try {
      if (mode === 'Recurring') {
        await createAutomation({ objective, interval_seconds: interval });
        navigate('/app/automations');
      } else {
        if (files.length > 5 || files.some((f) => f.size > 1 << 20)) throw new Error('Attach at most 5 files of up to 1 MB each.');
        const attachments = await Promise.all(files.map(async (f) => ({ name: f.name, content: base64(new Uint8Array(await f.arrayBuffer())) })));
        const { id } = await createObjective({ objective, inject_failure: showFailure, require_approval: mode !== 'Autonomous', project: project.trim() || undefined, max_tokens: +limit > 0 ? Math.round(+limit * 1000) : undefined, max_seconds: +minutes > 0 ? Math.ceil(+minutes * 60) : undefined, attachments, model: model === 'Server default' ? undefined : model, tools: off.length && conns.state === 'ready' ? conns.data.filter((c) => !off.includes(c)) : undefined, agent: chosen?.name });
        navigate('/app/objective/' + id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  const about = MODES.find(([m]) => m === mode)![1];
  return (
    <form onSubmit={submit} className="rounded-[10px] border-2 border-ink bg-surface shadow-lift">
      <label className="block p-4 pb-2">
        <span className="sr-only">Objective</span>
        <textarea
          ref={area}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => (e.metaKey || e.ctrlKey) && e.key === 'Enter' && e.currentTarget.form?.requestSubmit()}
          rows={3}
          maxLength={4000}
          placeholder="Describe the outcome you want. For example: find out why checkout errors doubled last night and propose a fix."
          className="serif block w-full resize-none bg-transparent text-[19px] leading-snug outline-none placeholder:font-sans placeholder:text-[15px] placeholder:font-normal placeholder:text-muted sm:text-[21px]"
        />
      </label>
      {(files.length > 0 || (org === 'demo' && resources.length > 0)) && (
        <ul className="flex flex-wrap gap-1.5 px-4 pb-2">
          {[...files.map((f) => f.name), ...(org === 'demo' ? resources : [])].map((f) => (
            <li key={f} className="rounded-[4px] border border-ink bg-lilac-wash px-1.5 py-0.5 text-[11.5px]">{f}</li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2 border-t-[1.5px] border-ink bg-paper px-3 py-2">
        <Seg label="Execution mode" value={mode} onChange={setMode} options={MODES.map(([m]) => m)} />
        {org === 'demo' ? (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            Budget
            <span className="flex items-center rounded-[6px] border-[1.5px] border-ink bg-surface pl-2">
              $<input type="number" min={1} max={500} step={1} value={budget} onChange={(e) => setBudget(Math.min(500, Math.max(1, +e.target.value || 1)))} className="num h-8 w-12 bg-transparent px-1 outline-none" />
            </span>
          </label>
        ) : mode !== 'Recurring' && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2" title="The most model tokens this objective may use, in thousands. It fails when it gets there. Empty uses the server's limit.">
            Token limit
            <span className="flex items-center rounded-[6px] border-[1.5px] border-ink bg-surface pr-2">
              <input type="number" min={1} step={1} value={limit} onChange={(e) => setLimit(e.target.value)} placeholder="Server's" className="num h-8 w-20 bg-transparent px-2 outline-none placeholder:text-muted" />k
            </span>
          </label>
        )}
        {org === 'local' && mode !== 'Recurring' && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2" title="The most minutes this objective may take, waiting for your decisions included. It fails when they are up, and you can continue it. Empty uses the server's limit.">
            Time limit
            <span className="flex items-center rounded-[6px] border-[1.5px] border-ink bg-surface pr-2">
              <input type="number" min={1} step={1} value={minutes} onChange={(e) => setMinutes(e.target.value)} placeholder="None" className="num h-8 w-16 bg-transparent px-2 outline-none placeholder:text-muted" />min
            </span>
          </label>
        )}
        {mode === 'Recurring' && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            Runs
            <select value={interval} onChange={(e) => setInterval_(+e.target.value)} className={input + ' h-8'}>
              <option value={3600}>every hour</option>
              <option value={86400}>every day</option>
              <option value={604800}>every week</option>
            </select>
          </label>
        )}
        {org === 'local' && mode !== 'Recurring' && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            Project
            <input value={project} onChange={(e) => setProject(e.target.value)} maxLength={60} list="composer-projects" placeholder="None" className={input + ' h-8 w-36'} />
            <datalist id="composer-projects">{projects.state === 'ready' && projects.data.map((p) => <option key={p} value={p} />)}</datalist>
          </label>
        )}
        {(org === 'demo' || (mode !== 'Recurring' && models.state === 'ready' && models.data.length > 0)) && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            <span className="sr-only">Model</span>
            <select value={model} onChange={(e) => setModel(e.target.value)} className={input + ' h-8 w-44'}>
              <option>Server default</option>
              {models.state === 'ready' && models.data.map((m) => <option key={m}>{m}</option>)}
            </select>
          </label>
        )}
        {mode !== 'Recurring' && agents.state === 'ready' && agents.data.length > 0 && (
          <label className="flex items-center gap-1.5 text-[12.5px] text-ink-2">
            Agent
            <select value={agent} onChange={(e) => setAgent(e.target.value)} className={input + ' h-8 w-40'}>
              <option value="">Mycel's own</option>
              {agents.data.map((a) => <option key={a.name}>{a.name}</option>)}
            </select>
          </label>
        )}
        <label className="flex h-8 cursor-pointer items-center gap-1.5 rounded-[6px] px-2 text-[12.5px] text-ink-2 hover:bg-sunk">
          <Paperclip size={13} /> Attach
          <input type="file" multiple className="sr-only" onChange={(e) => setFiles([...(e.target.files ?? [])])} />
        </label>
        {conns.state === 'ready' && conns.data.length > 0 && (org === 'demo' || mode !== 'Recurring') && (
          <details className="relative text-[12.5px]">
            {/* On a server the list holds the tools left out, so a new tool is on until it is turned off. */}
            <summary className="flex h-8 cursor-pointer list-none items-center rounded-[6px] px-2 text-ink-2 hover:bg-sunk">{org === 'demo' ? `Resources${resources.length ? ` (${resources.length})` : ''}` : `Tools${off.length ? ` (${conns.data.length - off.length} of ${conns.data.length})` : ''}`}</summary>
            <ul className="absolute right-0 z-20 mt-1 w-64 rounded-[8px] border-[1.5px] border-ink bg-surface p-1.5 shadow-lift">
              {conns.data.map((c) => {
                const on = org === 'demo' ? resources.includes(c) : !resources.includes(c);
                return (
                  <li key={c}>
                    <label className="flex cursor-pointer items-center gap-2 rounded-[4px] px-2 py-1 hover:bg-lilac-wash">
                      <input type="checkbox" className="accent-[var(--brand)]" checked={on} disabled={org === 'local' && on && conns.data.length - off.length === 1} onChange={() => setResources((r) => (r.includes(c) ? r.filter((x) => x !== c) : [...r, c]))} />
                      {org === 'demo' ? c : (TOOL_NAMES[c] ?? c)}
                    </label>
                  </li>
                );
              })}
            </ul>
          </details>
        )}
        <Button type="submit" disabled={busy || !text.trim()} className="ml-auto">
          {busy ? 'Starting' : mode === 'Recurring' ? 'Create automation' : 'Start'} <ArrowRight size={14} />
        </Button>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-[12px] text-muted">
        <span><b className="text-ink">{mode}.</b> {about}</span>
        {org === 'local' && mode !== 'Recurring' && (
          <label className="flex cursor-pointer items-center gap-1.5">
            <input type="checkbox" className="accent-[var(--brand)]" checked={showFailure} onChange={(e) => setShowFailure(e.target.checked)} />
            Inject a tool failure, to watch recovery
          </label>
        )}
      </div>
      {chosen && mode !== 'Recurring' && (
        <div className="border-t border-line px-4 py-2 text-[12px] text-ink-2">
          <p>{chosen.summary}{chosen.tools?.length ? ` It gets at most: ${chosen.tools.map((t) => TOOL_NAMES[t] ?? t).join(', ')}.` : ''}</p>
          <details><summary className="cursor-pointer">Read its brief</summary><p className="mt-1 whitespace-pre-wrap">{chosen.brief}</p></details>
        </div>
      )}
      {org === 'local' && files.length > 0 && <p className="border-t border-line px-4 py-1.5 text-[11.5px] text-muted">{mode === 'Recurring' ? 'A recurring objective runs without attached files.' : 'Each agent finds these files in its directory, under attachments/.'}</p>}
      {error && <div className="border-t border-line p-3"><ErrorState error={error} /></div>}
    </form>
  );
}

function RowLink({ w, meta }: { w: Row; meta?: React.ReactNode }) {
  const body = (
    <>
      <span className="min-w-0 grow truncate">{w.objective}</span>
      <span className="shrink-0 text-[12px] text-muted">{meta}</span>
    </>
  );
  const cls = 'flex items-center gap-3 border-b border-line py-2.5 last:border-0';
  return w.id.startsWith('auto:') ? <Link to="/app/automations" className={cls + ' hover:text-brand'}>{body}</Link> : <Link to={'/app/objective/' + w.id} className={cls + ' hover:text-brand'}>{body}</Link>;
}

function HomeList({ title, rows, empty, meta, more }: { title: string; rows: Row[]; empty: string; meta: (w: Row) => React.ReactNode; more?: string }) {
  return (
    <section className="min-w-0">
      <div className="flex items-baseline justify-between border-b-[1.5px] border-ink pb-1.5">
        <h3 className="serif text-[18px]">{title}</h3>
        {more && rows.length > 0 && <Link to={more} className="text-[12.5px] text-brand underline">See all</Link>}
      </div>
      {rows.length === 0 ? <p className="py-3 text-[13px] text-muted">{empty}</p> : rows.slice(0, 4).map((w) => <RowLink key={w.id} w={w} meta={meta(w)} />)}
    </section>
  );
}

export function Home() {
  const work = useWork();
  const { org } = useOrg();
  const [, setParams] = useSearchParams();
  return (
    <Page>
      <h2 className="display mt-4 text-[clamp(2rem,5vw,3.25rem)] sm:mt-10">What would you like to <em>accomplish?</em></h2>
      <div className="mt-6"><Composer /></div>
      <div className="mt-10">
        <Remote r={work} label="Loading your work">
          {(rows) => {
            const by = (s: WorkState) => rows.filter((w) => w.state === s);
            return (
              <div className="grid gap-x-10 gap-y-8 md:grid-cols-2">
                <HomeList title="In progress" rows={by('In progress')} more="/app/work" empty="Nothing is running. Start an objective above." meta={(w) => (w.progress !== undefined ? `${Math.round(w.progress * 100)}%` : w.created ? ago(w.created) : '')} />
                <HomeList title="Waiting for your decision" rows={by('Awaiting input')} more="/app/inbox" empty="No decisions are waiting." meta={(w) => `${w.decisions} to review`} />
                <HomeList title="Recent deliverables" rows={by('Completed')} more="/app/artifacts" empty="Finished work appears here." meta={(w) => (w.created ? ago(w.created) : `${w.deliverables} files`)} />
                <HomeList title="Scheduled" rows={by('Scheduled')} more="/app/automations" empty="Nothing is scheduled." meta={(w) => w.due} />
              </div>
            );
          }}
        </Remote>
      </div>
      <section className="mt-10 pb-10">
        <h3 className="serif text-[18px]">Ideas to start from</h3>
        <ul className="mt-2 grid gap-2 sm:grid-cols-2">
          {SUGGESTED.map((s) => (
            <li key={s}>
              <button type="button" onClick={() => setParams({ objective: s })} className="w-full rounded-[8px] border-[1.5px] border-ink bg-surface px-3 py-2.5 text-left text-[13.5px] hover:bg-pop hover:text-pop-ink">{s}</button>
            </li>
          ))}
        </ul>
        {org === 'demo' && <p className="mt-3 text-[12px] text-muted">In the demonstration, Start opens a recorded example run.</p>}
      </section>
    </Page>
  );
}

/* ───────────────────────── Work ───────────────────────── */

const STATES: WorkState[] = ['In progress', 'Awaiting input', 'Scheduled', 'Completed', 'Failed'];
const tone = (s: WorkState) => (s === 'In progress' ? 'active' : s === 'Awaiting input' || s === 'Scheduled' ? 'waiting' : s === 'Completed' ? 'done' : 'failed') as 'active' | 'waiting' | 'done' | 'failed';
const href = (w: Row) => (w.id.startsWith('auto:') ? '/app/automations' : '/app/objective/' + w.id);

export function Work() {
  const work = useWork();
  const [view, setView] = useLocalState<'List' | 'Board' | 'Calendar'>('mycel-work-view', 'List');
  const [q, setQ] = useState('');
  const [state, setState] = useState<WorkState | 'All'>('All');
  const [project, setProject] = useState('All');
  const [saved, setSaved] = useLocalState<{ name: string; q: string; state: string; project: string }[]>('mycel-work-saved', []);
  return (
    <Page wide>
      <div className="flex flex-wrap items-center gap-2">
        <Seg label="View" value={view} onChange={setView} options={[['List', <><List size={13} /> List</>], ['Board', <><Columns3 size={13} /> Board</>], ['Calendar', <><CalendarDays size={13} /> Calendar</>]]} />
        <label className="grow basis-48"><span className="sr-only">Search work</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search objectives" className={input + ' w-full'} /></label>
        <label><span className="sr-only">Status</span>
          <select value={state} onChange={(e) => setState(e.target.value as WorkState | 'All')} className={input}><option value="All">Any status</option>{STATES.map((s) => <option key={s}>{s}</option>)}</select>
        </label>
        <Remote r={work}>{(rows) => {
          const projects = [...new Set(rows.map((r) => r.project).filter(Boolean))] as string[];
          return projects.length ? <label><span className="sr-only">Project</span><select value={project} onChange={(e) => setProject(e.target.value)} className={input}><option value="All">Any project</option>{projects.map((p) => <option key={p}>{p}</option>)}</select></label> : null;
        }}</Remote>
        <Button variant="quiet" size="md" disabled={!q && state === 'All' && project === 'All'} onClick={() => {
          const name = window.prompt('Name this view');
          if (name?.trim()) setSaved([...saved.filter((s) => s.name !== name.trim()), { name: name.trim().slice(0, 40), q, state, project }]);
        }}>Save view</Button>
      </div>
      {saved.length > 0 && (
        <ul className="mt-2 flex flex-wrap items-center gap-1.5 text-[12.5px]">
          <li className="text-muted">Saved views</li>
          {saved.map((s) => (
            <li key={s.name} className="flex overflow-hidden rounded-[5px] border border-ink bg-surface">
              <button type="button" className="px-2 py-0.5 hover:bg-pop hover:text-pop-ink" onClick={() => { setQ(s.q); setState(s.state as WorkState | 'All'); setProject(s.project); }}>{s.name}</button>
              <button type="button" aria-label={`Delete saved view ${s.name}`} className="border-l border-ink px-1.5 text-muted hover:bg-ember-wash hover:text-ember" onClick={() => setSaved(saved.filter((x) => x.name !== s.name))}>×</button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-4">
        <Remote r={work} label="Loading work">
          {(all) => {
            const rows = all.filter((w) => (state === 'All' || w.state === state) && (project === 'All' || w.project === project) && w.objective.toLowerCase().includes(q.toLowerCase()));
            if (all.length === 0) return <Empty title="No work yet." action={<Button to="/app?new=1">Start an objective</Button>}>Everything you ask Mycel to do is tracked here, from first plan to final result.</Empty>;
            if (rows.length === 0) return <Empty title="Nothing matches these filters." action={<Button variant="quiet" onClick={() => { setQ(''); setState('All'); setProject('All'); }}>Clear filters</Button>} />;
            if (view === 'Board')
              return (
                <div className="grid gap-3 overflow-x-auto pb-2 [grid-template-columns:repeat(5,minmax(15rem,1fr))]">
                  {STATES.map((s) => (
                    <section key={s} aria-label={s}>
                      <h3 className="flex items-center justify-between border-b-[1.5px] border-ink pb-1.5 text-[13px] font-semibold"><Status status={s} tone={tone(s)} /><span className="num text-muted">{rows.filter((w) => w.state === s).length}</span></h3>
                      <ul className="mt-2 space-y-2">
                        {rows.filter((w) => w.state === s).map((w) => (
                          <li key={w.id}>
                            <Link to={href(w)} className="block rounded-[8px] border-[1.5px] border-ink bg-surface p-2.5 hover:shadow-[3px_3px_0_var(--ink)]">
                              <span className="line-clamp-3">{w.objective}</span>
                              <span className="mt-1.5 block text-[11.5px] text-muted">{[w.project, w.due, w.deliverables ? `${w.deliverables} deliverable${w.deliverables > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · ')}</span>
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ))}
                </div>
              );
            if (view === 'Calendar') {
              const sched = rows.filter((w) => w.due);
              const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
              const recurring = sched.filter((w) => !days.some((d) => w.due!.startsWith(d)));
              return (
                <>
                  <div className="grid overflow-hidden rounded-[8px] border-[1.5px] border-ink bg-surface sm:grid-cols-7">
                    {days.map((d) => (
                      <section key={d} className="min-h-28 border-b border-line p-2 last:border-0 sm:border-r sm:border-b-0">
                        <h3 className="text-[12px] font-semibold text-muted">{d}</h3>
                        {sched.filter((w) => w.due!.startsWith(d)).map((w) => (
                          <Link key={w.id} to={href(w)} className="mt-1.5 block rounded-[5px] border border-ink bg-pop p-1.5 text-[12px] leading-snug text-pop-ink">
                            <b className="num block font-mono text-[10.5px]">{w.due!.slice(4)}</b>{w.objective}
                          </Link>
                        ))}
                      </section>
                    ))}
                  </div>
                  {recurring.length > 0 && <ul className="mt-4 rounded-[8px] border-[1.5px] border-ink bg-surface px-3">{recurring.map((w) => <RowLink key={w.id} w={w} meta={w.due} />)}</ul>}
                  {sched.length === 0 && <p className="mt-3 text-[13px] text-muted">Nothing in this view has a schedule.</p>}
                </>
              );
            }
            return (
              <div className="overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface">
                <table className="w-full min-w-[42rem] text-left">
                  <thead className="border-b-[1.5px] border-ink text-[12px] text-muted"><tr>{['Objective', 'Status', 'Project', 'Deliverables', 'When'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
                  <tbody>
                    {rows.map((w) => (
                      <tr key={w.id} className="border-b border-line last:border-0 hover:bg-lilac-wash">
                        <td className="max-w-[32rem] px-3 py-2.5"><Link to={href(w)} className="block truncate font-medium hover:underline">{w.objective}</Link></td>
                        <td className="px-3 py-2.5"><Status status={w.state} tone={tone(w.state)} /></td>
                        <td className="px-3 py-2.5 text-ink-2">{w.project ?? '—'}</td>
                        <td className="num px-3 py-2.5">{w.deliverables || '—'}</td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-muted">{w.due ?? (w.created ? ago(w.created) : w.elapsed || '—')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }}
        </Remote>
      </div>
    </Page>
  );
}

/* ───────────────────────── Projects ───────────────────────── */

/** The local workspace's projects: the names its objectives and notes were filed under. */
function LocalProjects() {
  const work = useWork();
  const notes = useRemote(() => listNotes(''), 5000, 'project-notes');
  const navigate = useNavigate();
  const [open, setOpen] = useState('');
  const [name, setName] = useState('');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [error, setError] = useState<string | null>(null);
  if (work.state !== 'ready') return <Page><Remote r={work} label="Loading projects">{() => null}</Remote></Page>;
  if (notes.state !== 'ready') return <Page><Remote r={notes} label="Loading projects">{() => null}</Remote></Page>;
  const names = [...new Set([...work.data, ...notes.data].flatMap((x) => (x.project ? [x.project] : [])))].sort((a, b) => a.localeCompare(b));
  const act = (fn: () => Promise<unknown>) => fn().then(() => { setError(null); notes.refresh(); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  const create = (
    <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) navigate('/app?project=' + encodeURIComponent(name.trim())); }}>
      <label className="min-w-0 grow"><span className="sr-only">New project name</span><input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="New project name" className={input + ' w-full'} /></label>
      <Button type="submit" variant="outline" disabled={!name.trim()}>Start</Button>
    </form>
  );
  if (!names.length) return <Page><Empty title="No projects yet." action={<div className="mx-auto max-w-sm">{create}</div>}>A project groups objectives and keeps notes that only its own agents are given. Name one and start its first objective.</Empty></Page>;
  const current = names.includes(open) ? open : names[0];
  const rows = work.data.filter((w) => w.project === current);
  const mine = notes.data.filter((n) => n.project === current);
  return (
    <Page wide>
      <div className="grid gap-6 lg:grid-cols-[17rem_1fr]">
        <div>
          <ul className="space-y-2">
            {names.map((x) => (
              <li key={x}>
                <button type="button" aria-pressed={x === current} onClick={() => setOpen(x)} className={'w-full rounded-[8px] border-[1.5px] border-ink p-3 text-left ' + (x === current ? 'bg-brand text-brand-ink shadow-[3px_3px_0_var(--ink)]' : 'bg-surface hover:bg-lilac-wash')}>
                  <span className="serif block text-[17px]">{x}</span>
                  <span className={'block text-[12.5px] ' + (x === current ? 'opacity-85' : 'text-muted')}>{work.data.filter((w) => w.project === x).length} objectives · {notes.data.filter((n) => n.project === x).length} notes</span>
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-4">{create}</div>
        </div>
        <div>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h2 className="display text-[2.25rem]">{current}</h2>
            <Button to={'/app?project=' + encodeURIComponent(current)}>New objective</Button>
          </div>
          <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-2 text-[13px]">
            {[['Objectives', rows.length], ['Completed', rows.filter((w) => w.state === 'Completed').length], ['Failed', rows.filter((w) => w.state === 'Failed').length], ['Notes', mine.length]].map(([k, v]) => <div key={k}><dt className="text-muted">{k}</dt><dd className="num serif text-[22px]">{v}</dd></div>)}
          </dl>
          <h3 className="serif mt-8 border-b-[1.5px] border-ink pb-1.5 text-[18px]">Objectives</h3>
          {rows.length ? rows.map((w) => <RowLink key={w.id} w={w} meta={<Status status={w.state} tone={tone(w.state)} />} />) : <p className="py-3 text-[13px] text-muted">None yet.</p>}
          <h3 className="serif mt-8 border-b-[1.5px] border-ink pb-1.5 text-[18px]">Notes for this project's agents</h3>
          <p className="mt-2 text-[13px] text-muted">Agents working in {current} are given these with every task, along with the notes under Memory that are for everyone.</p>
          <form className="mt-3 grid gap-2 sm:grid-cols-[14rem_1fr_auto]" onSubmit={(e) => { e.preventDefault(); if (title.trim() && content.trim()) act(() => createNote({ title: title.trim(), content: content.trim(), project: current })).then(() => { setTitle(''); setContent(''); }); }}>
            <label><span className="sr-only">Title</span><input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="Title" className={input + ' w-full'} /></label>
            <label><span className="sr-only">What this project's agents should know</span><input value={content} onChange={(e) => setContent(e.target.value)} maxLength={4000} placeholder="What this project's agents should know" className={input + ' w-full'} /></label>
            <Button type="submit" disabled={!title.trim() || !content.trim()}>Add</Button>
          </form>
          {error && <div className="mt-3"><ErrorState error={error} /></div>}
          <ul className="mt-2">
            {mine.map((n) => (
              <li key={n.id} className="flex items-start gap-3 border-b border-line py-3">
                <div className="min-w-0 grow"><p className="font-semibold">{n.title}</p><p className="text-ink-2">{n.content}</p></div>
                <button type="button" aria-label={`Delete the note ${n.title}`} onClick={() => act(() => deleteNote(n.id))} className="rounded-[6px] p-1.5 text-muted hover:bg-sunk hover:text-ink"><Trash2 size={14} /></button>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Page>
  );
}

export function Projects() {
  const { org } = useOrg();
  const [open, setOpen] = useState(PROJECTS[0].id);
  if (org === 'local') return <LocalProjects />;
  const p = PROJECTS.find((x) => x.id === open)!;
  const rows = WORK.filter((w) => w.project === p.name);
  return (
    <Page wide>
      <div className="grid gap-6 lg:grid-cols-[17rem_1fr]">
        <ul className="space-y-2">
          {PROJECTS.map((x) => (
            <li key={x.id}>
              <button type="button" aria-pressed={x.id === open} onClick={() => setOpen(x.id)} className={'w-full rounded-[8px] border-[1.5px] border-ink p-3 text-left ' + (x.id === open ? 'bg-brand text-brand-ink shadow-[3px_3px_0_var(--ink)]' : 'bg-surface hover:bg-lilac-wash')}>
                <span className="serif block text-[17px]">{x.name}</span>
                <span className={'block text-[12.5px] ' + (x.id === open ? 'opacity-85' : 'text-muted')}>{x.about}</span>
              </button>
            </li>
          ))}
        </ul>
        <div>
          <h2 className="display text-[2.25rem]">{p.name}</h2>
          <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-2 text-[13px]">
            {[['Objectives', p.objectives], ['Artifacts', p.artifacts], ['Knowledge entries', p.knowledge]].map(([k, v]) => <div key={k}><dt className="text-muted">{k}</dt><dd className="num serif text-[22px]">{v}</dd></div>)}
            <div><dt className="text-muted">Shared resources</dt><dd className="mt-1 flex flex-wrap gap-1.5">{p.resources.map((r) => <span key={r} className="rounded-[4px] border border-ink bg-surface px-1.5 py-0.5 font-mono text-[11px]">{r}</span>)}</dd></div>
          </dl>
          <h3 className="serif mt-8 border-b-[1.5px] border-ink pb-1.5 text-[18px]">Objectives</h3>
          {rows.map((w) => <RowLink key={w.id} w={w} meta={<Status status={w.state} tone={tone(w.state)} />} />)}
          <h3 className="serif mt-8 border-b-[1.5px] border-ink pb-1.5 text-[18px]">Recent artifacts</h3>
          {ARTIFACTS.filter((a) => rows.some((w) => w.objective.toLowerCase().includes(a.from.split(' ')[0].toLowerCase()))).concat(ARTIFACTS.slice(0, 1)).slice(0, 3).map((a) => (
            <Link key={a.id} to="/app/artifacts" className="flex justify-between gap-3 border-b border-line py-2.5 hover:text-brand"><span>{a.title}</span><span className="text-[12px] text-muted">{a.kind} · {a.updated}</span></Link>
          ))}
        </div>
      </div>
    </Page>
  );
}

/* ───────────────────────── Swarms ───────────────────────── */

function Constellation({ agents, progress, sleeping }: { agents: number; progress: number; sleeping?: boolean }) {
  const n = Math.max(agents, 1);
  return (
    <svg viewBox="-50 -50 100 100" aria-hidden className="h-28 w-full">
      {Array.from({ length: n }, (_, i) => {
        const a = (i / n) * Math.PI * 2 - Math.PI / 2;
        const r = 30 + (i % 2) * 8;
        const done = i / n < progress;
        return (
          <g key={i} opacity={sleeping ? 0.4 : 1}>
            <path d={`M0 0 Q${Math.cos(a + 0.4) * r * 0.5} ${Math.sin(a + 0.4) * r * 0.5} ${Math.cos(a) * r} ${Math.sin(a) * r}`} fill="none" stroke="var(--hypha)" strokeWidth={1.2} />
            <circle cx={Math.cos(a) * r} cy={Math.sin(a) * r} r={5} fill={agents === 0 ? 'var(--surface)' : done ? 'var(--lilac)' : 'var(--brand)'} stroke="var(--ink)" strokeWidth={1.5} />
          </g>
        );
      })}
      <rect x={-8} y={-8} width={16} height={16} rx={3} fill="var(--pop)" stroke="var(--ink)" strokeWidth={1.5} />
    </svg>
  );
}

export function Swarms() {
  const work = useWork();
  const runs = useRuns();
  const { org } = useOrg();
  const local = org === 'local';
  const refresh = () => work.state === 'ready' && work.refresh();
  // Agents in each swarm, counted from what the server recorded.
  const crew = new Map(runs.state === 'ready' ? runs.data.map((run) => [run.id, agentsOf([run]).length]) : []);
  const [view, setView] = useLocalState<'List' | 'Visual'>('mycel-swarm-view', 'List');
  const [halted, setHalted] = useState<Record<string, 'paused' | 'terminated'>>({});
  const kind = (w: Row) => (halted[w.id] === 'terminated' ? 'Terminated' : halted[w.id] === 'paused' || (w.held && (w.state === 'In progress' || w.state === 'Awaiting input')) ? 'Paused' : w.state === 'Scheduled' ? 'Scheduled' : w.state === 'Completed' ? 'Completed' : w.state === 'Failed' ? 'Failed' : w.sleeping ? 'Sleeping' : 'Active');
  return (
    <Page wide>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-[60ch] text-ink-2">Every objective gets a swarm that Mycel assembles for it. You never define the hierarchy; you can watch, steer, pause or stop it.</p>
        <Seg label="View" value={view} onChange={setView} options={[['List', <><List size={13} /> List</>], ['Visual', <><Network size={13} /> Visual</>]]} />
      </div>
      <div className="mt-4">
        <Remote r={work} label="Loading swarms">
          {(all) => {
            const rows = all.filter((w) => !w.id.startsWith('auto:'));
            if (!rows.length) return <Empty title="No swarms yet." action={<Button to="/app?new=1">Start an objective</Button>}>A swarm forms when you start an objective.</Empty>;
            const controls = (w: Row) =>
              org === 'demo' && ['Active', 'Sleeping', 'Paused'].includes(kind(w)) ? (
                <span className="flex gap-1">
                  <Button variant="quiet" size="sm" aria-label={halted[w.id] ? 'Resume swarm' : 'Pause swarm'} onClick={() => setHalted((h) => { const n = { ...h }; if (n[w.id]) delete n[w.id]; else n[w.id] = 'paused'; return n; })}>{halted[w.id] ? <Play size={12} /> : <Pause size={12} />}</Button>
                  <Button variant="quiet" size="sm" to={'/app/objective/' + w.id}>Steer</Button>
                  <Button variant="danger" size="sm" aria-label="Terminate swarm" onClick={() => window.confirm('Terminate this swarm?') && setHalted((h) => ({ ...h, [w.id]: 'terminated' }))}><Square size={11} /></Button>
                </span>
              ) : local && (w.state === 'In progress' || w.state === 'Awaiting input') ? (
                <span className="flex gap-1">
                  <Button variant="quiet" size="sm" aria-label={w.held ? 'Resume swarm' : 'Pause swarm'} onClick={() => pauseObjective(w.id, !w.held).then(refresh, refresh)}>{w.held ? <Play size={12} /> : <Pause size={12} />}</Button>
                  <Button variant="quiet" size="sm" to={'/app/objective/' + w.id}>Steer</Button>
                  <Button variant="danger" size="sm" aria-label="Stop swarm" onClick={() => window.confirm('Stop this objective? Its agents stop at their next step and it ends as failed.') && cancelObjective(w.id).then(refresh, refresh)}><Square size={11} /></Button>
                </span>
              ) : null;
            if (view === 'Visual')
              return (
                <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {rows.map((w) => (
                    <li key={w.id} className="rounded-[10px] border-[1.5px] border-ink bg-surface p-3">
                      <Link to={'/app/objective/' + w.id} aria-label={`Open ${w.objective}`}><Constellation agents={w.agents ?? crew.get(w.id) ?? 2} progress={w.progress ?? 0} sleeping={kind(w) !== 'Active'} /></Link>
                      <Link to={'/app/objective/' + w.id} className="line-clamp-2 font-semibold hover:underline">{w.objective}</Link>
                      <div className="mt-2 flex items-center justify-between"><Status status={kind(w)} />{controls(w)}</div>
                    </li>
                  ))}
                </ul>
              );
            return (
              <div className="overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface">
                <table className="w-full min-w-[58rem] text-left">
                  <thead className="border-b-[1.5px] border-ink text-[12px] text-muted"><tr>{['Objective', 'Status', 'Agents', 'Progress', local ? 'Tokens' : 'Budget', local ? 'Run time' : 'Elapsed', 'Decisions', 'Deliverables', ''].map((h, i) => <th key={i} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
                  <tbody>
                    {rows.map((w) => (
                      <tr key={w.id} className="border-b border-line last:border-0">
                        <td className="max-w-[19rem] px-3 py-2.5"><Link to={'/app/objective/' + w.id} className="block truncate font-medium hover:underline">{w.objective}</Link></td>
                        <td className="px-3 py-2.5"><Status status={kind(w)} /></td>
                        <td className="num px-3 py-2.5">{w.agents ?? crew.get(w.id) ?? '—'}</td>
                        <td className="px-3 py-2.5">{w.progress !== undefined ? <span className="flex items-center gap-2"><span className="h-2 w-20 overflow-hidden rounded-full border border-ink bg-paper"><span className="block h-full bg-brand" style={{ width: `${w.progress * 100}%` }} /></span><span className="num text-[12px]">{Math.round(w.progress * 100)}%</span></span> : '—'}</td>
                        <td className="num px-3 py-2.5 whitespace-nowrap">{w.budget ? `$${(w.spent ?? 0).toFixed(2)} / $${w.budget.toFixed(2)}` : w.tokens ? w.tokens.toLocaleString() : '—'}</td>
                        <td className="px-3 py-2.5 whitespace-nowrap text-muted">{w.elapsed || (w.seconds !== undefined ? `${span(w.seconds)}, ${w.created ? ago(w.created) : ''}` : w.created ? ago(w.created) : '—')}</td>
                        <td className="num px-3 py-2.5">{w.decisions ? <Link to="/app/inbox" className="rounded-[4px] border border-ink bg-pop px-1.5 font-semibold text-pop-ink">{w.decisions}</Link> : '—'}</td>
                        <td className="num px-3 py-2.5">{w.deliverables || '—'}</td>
                        <td className="px-3 py-2">{controls(w)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }}
        </Remote>
        {org === 'local' && <p className="mt-3 text-[12px] text-muted">Open an objective to see its live swarm and steer it. A paused swarm finishes the step it is on, then waits.</p>}
      </div>
    </Page>
  );
}

/* ───────────────────────── Inbox ───────────────────────── */

const Field = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <section className="border-t border-line py-3.5 sm:grid sm:grid-cols-[10rem_1fr] sm:gap-4"><h3 className="text-[12.5px] text-muted">{title}</h3><div className="mt-1 sm:mt-0">{children}</div></section>
);

export function Inbox() {
  const { org } = useOrg();
  const decides = useDecides();
  const live = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listPendingApprovals()), org === 'demo' ? 0 : 3000, org);
  const [resolved, setResolved] = useState<Record<string, string>>({});
  const [sel, setSel] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [offer, setOffer] = useState<PendingApproval | null>(null);

  const items: DemoRequest[] = useMemo(() => {
    if (org === 'demo') return REQUESTS;
    if (live.state !== 'ready') return [];
    return live.data.map((a) => ({ id: a.id, kind: 'Tool call', title: approvalTitle(a.action), from: a.key ?? 'Policy engine', objective: a.key ? 'A call from an outside AI' : a.objective, what: approvalAsk(a) ? `${a.key ?? 'An agent'} wants to ${approvalAsk(a)!.what}:\n${approvalAsk(a)!.detail}` : `Allow the action ${a.action} on ${a.resource}.`, why: a.key ? 'A person has to approve this call before it runs, because no rule allows it.' : `A person has to approve this call before it runs. The policy asks for that on this kind of action, or the objective was started with approvals on (reason code ${a.reason}).`, evidence: [], consequences: a.key ? 'The call runs once, exactly as shown, and the AI can read the result.' : 'The objective continues from where it stopped. If you reject, the objective ends as failed.', alternatives: [], age: ago(a.created_at).replace(' ago', ''), workspace: a.workspace_id }) as DemoRequest & { workspace: string | null });
  }, [org, live]);
  const open = items.filter((i) => !resolved[i.id]);
  const cur = items.find((i) => i.id === sel) ?? open[0];

  async function decide(r: DemoRequest, verdict: 'approved' | 'rejected' | 'changes requested') {
    setError(null);
    if (org === 'local') {
      if (verdict === 'changes requested') return;
      try {
        const asked = live.state === 'ready' ? live.data.find((a) => a.id === r.id) : undefined;
        await decideApproval(r.id, verdict === 'approved');
        if (verdict === 'approved' && asked?.call) setOffer(asked);
        if (live.state === 'ready') live.refresh();
      } catch (e) {
        return setError(e instanceof Error ? e.message : String(e));
      }
    } else if (verdict === 'approved') releaseDemo('demo-outage');
    setResolved((x) => ({ ...x, [r.id]: verdict }));
    setSel(null);
    setNote('');
  }

  if (offer?.call) return <OfferRule approval={{ ...offer, call: offer.call }} onDone={() => setOffer(null)} />;
  if (org === 'local' && live.state !== 'ready') return <Page><Remote r={live} label="Loading requests">{() => null}</Remote></Page>;
  if (!items.length) return <Page><Empty title="No decisions are waiting.">When an agent needs permission, wants to share data or proposes a change, the request arrives here with the reasons and the evidence.</Empty></Page>;
  return (
    <div className="grid h-full md:grid-cols-[21rem_1fr]">
      <ul aria-label="Requests" className={'overflow-y-auto border-ink md:border-r-[1.5px] ' + (sel ? 'hidden md:block' : '')}>
        {items.map((r) => (
          <li key={r.id}>
            <button type="button" aria-current={cur?.id === r.id} onClick={() => setSel(r.id)} className={'block w-full border-b border-line px-4 py-3 text-left ' + (cur?.id === r.id ? 'bg-surface' : 'hover:bg-sunk') + (resolved[r.id] ? ' opacity-55' : '')}>
              <span className="flex justify-between gap-2 text-[11.5px] text-muted"><span>{r.kind}</span><span>{resolved[r.id] ?? r.age}</span></span>
              <span className="mt-0.5 block font-semibold">{r.title}</span>
              <span className="block truncate text-[12.5px] text-muted">{r.objective}</span>
            </button>
          </li>
        ))}
      </ul>
      {cur && (
        <article className={'overflow-y-auto p-4 sm:p-6 ' + (sel ? '' : 'hidden md:block')}>
          <button type="button" className="mb-3 text-[12.5px] text-brand underline md:hidden" onClick={() => setSel(null)}>Back to all requests</button>
          <p className="text-[12.5px] text-muted">{cur.kind} · from {cur.from} · {cur.objective}</p>
          <h2 className="serif mt-1 max-w-[34ch] text-[26px] leading-tight text-balance">{cur.title}</h2>
          <div className="mt-5 max-w-3xl">
            <Field title="What is requested"><p className="whitespace-pre-line">{cur.what}</p></Field>
            {cur.why && <Field title="Why it is needed"><p>{cur.why}</p></Field>}
            {cur.evidence.length > 0 && <Field title="Evidence"><ul className="space-y-1">{cur.evidence.map((e) => <li key={e} className="flex gap-2"><span className="mt-[7px] size-1.5 shrink-0 rounded-full bg-brand" />{e}</li>)}</ul></Field>}
            {cur.consequences && <Field title="If you approve"><p>{cur.consequences}</p></Field>}
            {cur.alternatives.length > 0 && <Field title="Other options"><ul className="space-y-1">{cur.alternatives.map((e) => <li key={e}>{e}</li>)}</ul></Field>}
            {'workspace' in cur && (cur as { workspace: string | null }).workspace && <Field title="Context"><Link className="text-brand underline" to={'/app/objective/' + (cur as { workspace: string }).workspace}>Open the objective</Link></Field>}
          </div>
          {error && <div className="mt-3 max-w-3xl"><ErrorState error={error} /></div>}
          {resolved[cur.id] ? (
            <p className="mt-5 inline-block rounded-[6px] border-[1.5px] border-ink bg-lilac-wash px-3 py-2 font-semibold">You marked this: {resolved[cur.id]}.</p>
          ) : !decides ? <p className="mt-5 text-[13.5px] text-muted">A manager or an admin decides this.</p> : (
            <div className="mt-5 max-w-3xl rounded-[10px] border-[1.5px] border-ink bg-surface p-3">
              {org === 'demo' && (
                <label className="block"><span className="text-[12.5px] text-muted">Note to the agent (needed when you request changes)</span>
                  <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} className="mt-1 block w-full resize-none rounded-[6px] border-[1.5px] border-ink bg-paper p-2 outline-none" />
                </label>
              )}
              <div className="mt-2 flex flex-wrap gap-2">
                <Button onClick={() => decide(cur, 'approved')}>Approve</Button>
                <Button variant="danger" onClick={() => decide(cur, 'rejected')}>Reject</Button>
                {org === 'demo' ? <Button variant="quiet" disabled={!note.trim()} onClick={() => decide(cur, 'changes requested')}>Request changes</Button> : <span className="self-center text-[12px] text-muted">Requesting changes needs a server update.</span>}
                {org === 'demo' && <DemoNote className="ml-auto self-center">Decisions here change nothing real</DemoNote>}
              </div>
            </div>
          )}
        </article>
      )}
    </div>
  );
}

/* ───────────────────────── Automations ───────────────────────── */

const DEMO_AUTOS = [
  { id: 'd1', objective: "Monitor competitors' pricing pages every morning.", trigger: 'Schedule', when: 'Every day at 07:00', limit: 2, notify: 'Slack #growth', memory: 'Remembers the last seen price for 14 products.', on: true, history: [['Today 07:00', 'Completed', '2 price changes found', 0.41], ['Yesterday 07:00', 'Completed', 'No changes', 0.22], ['Mon 07:00', 'Recovered', 'One page blocked the fetch. Used the cached copy.', 0.38]] },
  { id: 'd2', objective: 'Investigate new production errors.', trigger: 'Event', when: 'When Sentry reports a new error group', limit: 5, notify: 'Slack #platform', memory: 'Keeps a list of error groups already triaged.', on: true, history: [['Today 03:12', 'Awaiting approval', 'Fix ready. Waiting for you before opening the pull request.', 1.9], ['Sun 22:40', 'Completed', 'Duplicate of a known issue. Linked.', 0.3]] },
  { id: 'd3', objective: 'Generate a weekly market report.', trigger: 'Schedule', when: 'Every Monday at 08:00', limit: 6, notify: 'Email to the leadership list', memory: "Compares against last week's report.", on: true, history: [['Mon 08:00', 'Completed', '9-page report delivered', 3.2]] },
  { id: 'd4', objective: 'Review new customer complaints.', trigger: 'Webhook', when: 'POST /hooks/support-ticket', limit: 1, notify: 'Inbox only', memory: 'Tracks recurring themes across tickets.', on: false, history: [['Fri 16:05', 'Completed', 'Tagged as billing. Similar to 4 earlier tickets.', 0.12]] },
  { id: 'd5', objective: 'Audit incoming invoices.', trigger: 'Condition', when: 'When an invoice is over $5,000 or from a new vendor', limit: 3, notify: 'Slack #finance', memory: 'Knows approved vendors and their usual amounts.', on: true, history: [['Yesterday 11:30', 'Failed', 'The ledger API rejected the credentials.', 0.05], ['Tue 09:14', 'Completed', 'Flagged: tax rate does not match the vendor record.', 0.6]] },
] as const;

export function Automations() {
  const { org } = useOrg();
  const live = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listAutomations()), org === 'demo' ? 0 : 5000, org);
  const [text, setText] = useState('');
  const [interval, setInterval_] = useState(86400);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string>(DEMO_AUTOS[0].id);
  const [off, setOff] = useState<string[]>(DEMO_AUTOS.filter((a) => !a.on).map((a) => a.id));
  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      if (live.state === 'ready') live.refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const create = (
    <form
      className="flex flex-wrap gap-2 rounded-[10px] border-2 border-ink bg-surface p-3 shadow-lift"
      onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim() || org === 'demo') return;
        act(() => createAutomation({ objective: text.trim(), interval_seconds: interval })).then(() => setText(''));
      }}
    >
      <label className="grow basis-72"><span className="sr-only">What should Mycel keep doing?</span>
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} placeholder="Give Mycel a standing job, for example: check our status page and summarize incidents" className={input + ' h-10 w-full'} />
      </label>
      <label><span className="sr-only">How often</span>
        <select value={interval} onChange={(e) => setInterval_(+e.target.value)} className={input + ' h-10'}><option value={300}>Every 5 min</option><option value={3600}>Every hour</option><option value={86400}>Every day</option><option value={604800}>Every week</option></select>
      </label>
      <Button type="submit" className="h-10" disabled={!text.trim() || org === 'demo'}>Create automation</Button>
      {org === 'demo' && <p className="w-full text-[12px] text-muted">Creating automations works in the local workspace. Webhook, event and conditional triggers shown below are part of the demonstration.</p>}
    </form>
  );

  if (org === 'local')
    return (
      <Page>
        {create}
        {error && <div className="mt-3"><ErrorState error={error} /></div>}
        <div className="mt-6">
          <Remote r={live} label="Loading automations">
            {(list) => list.length === 0 ? <Empty title="No automations yet.">An automation is an objective that Mycel runs again on a schedule.</Empty> : (
              <ul className="rounded-[8px] border-[1.5px] border-ink bg-surface">
                {list.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-3 border-b border-line px-3 py-3 last:border-0">
                    <span className="min-w-0 grow basis-64"><span className="block font-semibold">{a.objective}</span><span className="text-[12.5px] text-muted">{every(a.interval_seconds)} · {a.last_run_at ? `last ran ${ago(a.last_run_at)}` : 'has not run yet'}</span></span>
                    <Status status={a.enabled ? 'Active' : 'Paused'} />
                    <Button variant="quiet" size="sm" onClick={() => act(() => toggleAutomation(a.id))}>{a.enabled ? 'Pause' : 'Resume'}</Button>
                    <Button variant="danger" size="sm" aria-label={`Delete automation: ${a.objective}`} onClick={() => window.confirm('Delete this automation?') && act(() => deleteAutomation(a.id))}><Trash2 size={12} /></Button>
                  </li>
                ))}
              </ul>
            )}
          </Remote>
        </div>
        <Watches />
      </Page>
    );

  const cur = DEMO_AUTOS.find((a) => a.id === open)!;
  return (
    <Page wide>
      {create}
      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_1.1fr]">
        <ul className="self-start rounded-[8px] border-[1.5px] border-ink bg-surface">
          {DEMO_AUTOS.map((a) => (
            <li key={a.id} className={'flex items-center gap-3 border-b border-line px-3 py-3 last:border-0 ' + (a.id === open ? 'bg-lilac-wash' : '')}>
              <button type="button" aria-pressed={a.id === open} onClick={() => setOpen(a.id)} className="min-w-0 grow text-left">
                <span className="block font-semibold">{a.objective}</span>
                <span className="text-[12.5px] text-muted">{a.trigger} · {a.when}</span>
              </button>
              <label className="flex shrink-0 cursor-pointer items-center gap-1.5 text-[12px]"><input type="checkbox" className="accent-[var(--brand)]" checked={!off.includes(a.id)} onChange={() => setOff((o) => (o.includes(a.id) ? o.filter((x) => x !== a.id) : [...o, a.id]))} />On</label>
            </li>
          ))}
        </ul>
        <section aria-label="Automation details">
          <h2 className="serif text-[22px] leading-tight">{cur.objective}</h2>
          <dl className="mt-3 grid grid-cols-[8rem_1fr] gap-y-1.5 text-[13px]">
            {[['Trigger', `${cur.trigger}: ${cur.when}`], ['Cost limit', `$${cur.limit.toFixed(2)} per run`], ['Notifies', cur.notify], ['Memory', cur.memory]].map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>)}
          </dl>
          <h3 className="serif mt-6 text-[17px]">History</h3>
          <ol className="mt-3 ml-1.5 border-l-[1.5px] border-ink">
            {cur.history.map(([when, state, note, cost]) => (
              <li key={when} className="relative pb-5 pl-5 last:pb-0">
                <span className={'absolute top-1 -left-[6.5px] size-3 rounded-full border-[1.5px] border-ink ' + (state === 'Completed' ? 'bg-brand' : state === 'Failed' ? 'bg-ember' : 'bg-pop')} />
                <p className="flex flex-wrap gap-x-3 text-[12.5px]"><b>{when}</b><span className={state === 'Failed' ? 'text-ember' : 'text-muted'}>{state}</span><span className="num text-muted">${(cost as number).toFixed(2)}</span></p>
                <p className="text-ink-2">{note}</p>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </Page>
  );
}
