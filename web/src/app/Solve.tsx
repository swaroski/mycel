import { Bot, Check, CircleHelp, Download, FilePen, FileText, FileUp, MoveHorizontal, NotebookText, RotateCw, Square, Trash2, Workflow, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Button, DemoNote, Empty, Loading, Status } from '../components/ui';
import {
  cancelSolve, createSolve, deleteSolve, getSolve, listLessons, listSolves, listSolvers, moveLimits, recheckSolve, reviewAgents, solveRequest, draftSolve, solverExample,
  type Discovery, type FullSolve, type Metrics, type Solve, type SolveCheck, type SolveRequest, type SolveStep, type SolverInfo, type Trial,
} from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useOrg } from './data';
import { Challenges, SetChallenge } from './Challenges';
import { DiscoverButton, Discovered } from './Discover';
import { base64, Page, Remote } from './Pages';
import { SolutionView } from './Solution';
import { asConstraints, asLimits, asParameters, input, Limits, Settings } from './SolveFields';
import { TakeIn } from './Problems';
import { KeepWatch, News } from './Watches';
import { WhatIf } from './WhatIf';
import { tablesIn } from './files';
import { matches, type Table, renamed } from './match';
import { VERDICTS, metricText, title, verdictTone } from './solve';

/** Half a megabyte, so only the demonstration loads it. */
const recorded = async () => (await import('./solve.recorded.json')).default as unknown as FullSolve[];
const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function Problem({ text }: { text: string }) {
  return <p role="alert" className="border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p>;
}

/* ───────────────────────── Start ───────────────────────── */

export function Solvers() {
  const { org } = useOrg();
  const solvers = useRemote(() => (org === 'demo' ? Promise.resolve(null) : listSolvers()), 0, org);
  const [params, setParams] = useSearchParams();
  const from = params.get('from');
  const picked = params.get('solver');
  // What was read from a description, for the form of the solver it led to.
  const [drafted, setDrafted] = useState<Drafted | null>(null);
  const [area, setArea] = useState('');
  return (
    <Page>
      <h2 className="display mt-4 text-[clamp(1.9rem,4.5vw,2.9rem)] sm:mt-8">Get an answer that has been <em>checked</em></h2>
      <p className="mt-3 max-w-[62ch] text-[14.5px] text-ink-2">
        A solver works your files through a tested algorithm. Separate code then reads the same files again and decides whether the answer holds. It uses no AI model.
      </p>
      <div className="mt-8">
        {org === 'demo' ? <Recorded /> : (
          <Remote r={solvers} label="Looking for solvers">
            {(found) => {
              if (!found?.installed) return (
                <Empty title="This server has no solvers yet.">
                  Install the Python package in <code className="font-mono text-[12px]">python/</code>, set <code className="font-mono text-[12px]">MYCEL_PYTHON</code> to that Python and start the server again. The README has the commands.
                </Empty>
              );
              const current = found.solvers.find((s) => s.name === picked);
              return (
                <>
                  <Describe solvers={found.solvers} onPick={(name, given) => { setDrafted(given); setParams({ solver: name }, { replace: true }); }} />
                  <FromFiles solvers={found.solvers} onPick={(name, given) => { setDrafted(given); setParams({ solver: name }, { replace: true }); }} />
                  <Areas solvers={found.solvers} area={area} onPick={setArea} />
                  <ul className="overflow-hidden rounded-[10px] border-2 border-ink bg-surface">
                    {found.solvers.filter((s) => !area || s.area === area || s === current).map((s) => (
                      <li key={s.name} className="border-b-[1.5px] border-ink last:border-0">
                        <button
                          type="button"
                          aria-pressed={s === current}
                          disabled={!!s.missing}
                          onClick={() => { setDrafted(null); setParams({ solver: s.name }, { replace: true }); }}
                          className={'grid w-full gap-x-6 gap-y-1 px-4 py-3.5 text-left sm:grid-cols-[14rem_1fr] ' + (s === current ? 'bg-brand text-brand-ink' : 'hover:bg-lilac-wash disabled:opacity-60')}
                        >
                          <span className="serif text-[19px] leading-tight">{title(s.name)}</span>
                          <span className="text-[13px]">{s.summary}{s.missing && <span className="mt-1 block font-mono text-[11.5px]">Cannot run here: {s.missing}</span>}</span>
                        </button>
                        {s.missing && s.saved_here && <Link to={(s.written_here ? '/app/solve/write?solver=' : '/app/solve/build?flow=') + s.name} className="block px-4 pb-3 text-[12.5px] font-semibold underline">{s.written_here ? 'Open it to repair or delete it' : 'Open the flow to delete it'}</Link>}
                      </li>
                    ))}
                  </ul>
                  <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
                    <Button variant="outline" to="/app/solve/build"><Workflow size={15} /> Join solvers into a flow</Button>
                    <Button variant="outline" to="/app/solve/write"><FilePen size={15} /> Write a solver</Button>
                    {found.solvers.some((s) => s.name === 'agent-review' && !s.missing) && <ReviewAgents />}
                  </div>
                  {(current || from) && <Form key={(from ?? '') + (current?.name ?? '') + JSON.stringify(drafted)} solvers={found.solvers} picked={current} from={from} drafted={drafted} />}
                  <Challenges solvers={found.solvers} />
                  <Lessons />
                  <History />
                </>
              );
            }}
          </Remote>
        )}
      </div>
    </Page>
  );
}

/** The headings that solvers come under, to look at one kind at a time. */
function Areas({ solvers, area, onPick }: { solvers: SolverInfo[]; area: string; onPick: (area: string) => void }) {
  const areas = [...new Set(solvers.map((s) => s.area))].sort((a, b) => +(a === 'Other') - +(b === 'Other') || a.localeCompare(b));
  if (solvers.length < 12 || areas.length < 2) return null;
  return (
    <div role="group" aria-label="Kinds of solvers" className="mb-3 flex flex-wrap gap-2">
      {['', ...areas].map((a) => <button key={a} type="button" aria-pressed={a === area} onClick={() => onPick(a)} className={'rounded-[6px] border-[1.5px] border-ink px-3 py-1.5 text-[13px] font-semibold ' + (a === area ? 'bg-ink text-paper' : 'bg-surface hover:bg-lilac-wash')}>{a || 'All'} <span className="num font-normal">{a ? solvers.filter((s) => s.area === a).length : solvers.length}</span></button>)}
    </div>
  );
}

function Recorded() {
  const runs = useRemote(recorded);
  return (
    <>
      <DemoNote>Real runs of thirty-one examples and a flow, recorded on 2026-12-29 and 30</DemoNote>
      <Remote r={runs}>{(all) => <ul className="mt-3 overflow-hidden rounded-[10px] border-2 border-ink bg-surface">
        {all.map((s) => (
          <li key={s.id} className="border-b-[1.5px] border-ink last:border-0">
            <Link to={'/app/solve/' + s.id} className="grid gap-x-6 gap-y-1 px-4 py-3.5 hover:bg-lilac-wash sm:grid-cols-[14rem_1fr]">
              <span className="serif text-[19px] leading-tight">{title(s.solver)}</span>
              <span className="text-[13px]">{s.result!.summary}</span>
            </Link>
          </li>
        ))}
      </ul>}</Remote>
      <p className="mt-3 text-[13px] text-muted">To solve your own files, switch to your local workspace.</p>
    </>
  );
}

interface Drafted { objective: string; constraints: string[]; note: string; files?: Record<string, File[]> }

/** A problem in the person's own words, and the solvers that suit it. Nothing runs until they press Solve. */
function Describe({ solvers, onPick }: { solvers: SolverInfo[]; onPick: (solver: string, drafted: Drafted) => void }) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [found, setFound] = useState<{ solvers: string[]; constraints: string[]; by_model: boolean } | null>(null);
  async function read(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const draft = await draftSolve(text.trim());
      setFound(draft);
      if (draft.solvers.length) onPick(draft.solvers[0], { objective: text.trim().slice(0, 300), constraints: draft.constraints, note: draft.by_model ? 'A model filled this in from your words. Check the limits before you solve.' : 'Found by the words you used. Set the limits you need.' });
    } catch (x) {
      setError(message(x));
    }
    setBusy(false);
  }
  return (
    <form onSubmit={read} className="mb-8 rounded-[10px] border-2 border-ink bg-lilac-wash p-4">
      <label className="block">
        <span className="serif text-[19px]">What do you want to work out?</span>
        <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} rows={2} placeholder="Decide which clinics to open for at most 1,500,000 so that people have the shortest way" className="mt-2 block w-full resize-y rounded-[6px] border-[1.5px] border-ink bg-surface px-3 py-2 text-[14px] outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-brand" />
      </label>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={busy || !text.trim()}>{busy ? 'Looking' : 'Find a solver'}</Button>
        <div role="status" className="text-[13px]">
          {found && !found.solvers.length && 'None of the solvers here suits that. Try other words, or have one made.'}
          {found && found.solvers.length > 0 && <>{title(found.solvers[0])} fits best{found.constraints.length > 0 && <>, with {found.constraints.join(' and ')}</>}. {found.by_model ? 'A model read this, so check the limits' : 'Only the words were matched, so set the limits'} in the form below.</>}
        </div>
      </div>
      {found && found.solvers.length > 1 && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-[13px]">Or
          {found.solvers.slice(1).filter((n) => solvers.some((s) => s.name === n)).map((n) => <button key={n} type="button" onClick={() => onPick(n, { objective: text.trim().slice(0, 300), constraints: [], note: 'Set the limits you need.' })} className="font-semibold underline underline-offset-4 hover:text-brand">{title(n)}</button>)}
        </div>
      )}
      {found && <div className="mt-3 flex flex-wrap items-center gap-3 text-[13px]">{found.solvers.length > 0 && 'If none of them fits:'} <DiscoverButton text={text} /></div>}
      {error && <div className="mt-3"><Problem text={error} /></div>}
    </form>
  );
}

/** Starts from files instead of a question: their columns say which solvers can use them. They are read here and sent nowhere. */
function FromFiles({ solvers, onPick }: { solvers: SolverInfo[]; onPick: (solver: string, drafted: Drafted) => void }) {
  const [files, setFiles] = useState<File[]>([]);
  const [tables, setTables] = useState<Table[]>([]);
  const [error, setError] = useState('');
  async function look(list: FileList | null) {
    if (!list?.length) return;
    const chosen = [...list].slice(0, 20);
    setError('');
    try {
      const read = (await Promise.all(chosen.map(async (f) => tablesIn(f.name, new Uint8Array(await f.arrayBuffer()))))).flat();
      // A sheet goes on as a CSV file of its own, written as solvers read it.
      setFiles(read.map((t) => new File([renamed(t.text, {})], t.name)));
      setTables(read);
    } catch (e) {
      setError(message(e));
    }
  }
  const found = matches(tables, solvers);
  return (
    <section aria-label="Start from your files" className="mb-8 rounded-[10px] border-2 border-dashed border-ink p-4" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void look(e.dataTransfer.files); }}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="serif text-[19px]">Or see what your files can answer</span>
        <label className="flex cursor-pointer items-center gap-1.5 rounded-[4px] text-[13.5px] font-semibold text-brand underline focus-within:outline-2 focus-within:outline-brand"><FileUp size={14} /> {files.length ? 'Choose other tables' : 'Choose tables, or drop them here'}<input type="file" multiple accept=".xlsx,.xlsm,.csv,.txt,.tsv" className="sr-only" onChange={(e) => void look(e.target.files)} /></label>
      </div>
      <div role="status" className="text-[13px]">
        {tables.length > 0 && <p className="mt-2 text-ink-2">{tables.map((t) => `${t.name} has ${t.rows.toLocaleString('en-US')} rows and ${t.columns.length} columns`).join('. ')}. {found.length ? 'These solvers know such columns:' : 'No solver here knows these columns. Describe your question above instead.'}</p>}
      </div>
      {found.length > 0 && (
        <ul className="mt-2">
          {found.slice(0, 8).map((m) => (
            <li key={m.solver} className="border-t border-line first:border-0">
              <button type="button" className="grid w-full gap-x-6 gap-y-0.5 py-2.5 text-left text-[13px] hover:bg-lilac-wash sm:grid-cols-[14rem_1fr]" onClick={() => onPick(m.solver, { objective: '', constraints: [], files: Object.fromEntries(Object.entries(m.files).map(([role, name]) => [role, files.filter((f) => f.name === name).slice(0, 1)])), note: m.lacks.length ? `Your files lack ${m.lacks.join(' and ')}.` : 'Your files are in place. Set the limits you need.' })}>
                <span className="font-semibold underline underline-offset-4">{title(m.solver)}</span>
                <span>{m.summary}<span className="mt-0.5 block text-[12.5px] text-ink-2">{m.lacks.length ? `Lacks ${m.lacks.join(', and ')}` : 'Ready to solve'}</span></span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <div className="mt-3"><Problem text={error} /></div>}
    </section>
  );
}

/** Hands what the agents here did to `agent-review`, and opens the answer. */
function ReviewAgents() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  return (
    <>
      <Button variant="outline" disabled={busy} onClick={() => { setBusy(true); setError(''); reviewAgents().then((r) => navigate('/app/solve/' + r.id), (e) => { setError(message(e)); setBusy(false); }); }}><Bot size={15} /> Review my agents</Button>
      {error && <Problem text={error} />}
    </>
  );
}

function Lessons() {
  const lessons = useRemote(listLessons, 0);
  // Nothing to learn from is nothing to show.
  if (lessons.state !== 'ready' || !lessons.data.length) return null;
  return (
    <section className="mt-12">
      <h3 className={heading}>What past solves show</h3>
      <ul>
        {lessons.data.map((l) => (
          <li key={l.solver} className="grid gap-x-6 gap-y-1 border-b border-line py-2.5 text-[13.5px] sm:grid-cols-[14rem_1fr]">
            <span className="font-semibold">{title(l.solver)}</span>
            <span><span className="num">{l.solved} of {l.runs} solved, {l.median_seconds.toFixed(1)} s in the middle</span>{l.advice.map((a) => <span key={a} className="mt-1 block border-l-4 border-brand pl-3">{a}</span>)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function History() {
  const solves = useRemote(listSolves, 3000);
  return (
    <section className="mt-12 pb-10">
      <h3 className={heading}>Earlier solves</h3>
      <Remote r={solves}>
        {(rows) => rows.length === 0 ? <p className="py-3 text-[13px] text-muted">What you solve is kept here with its files, until you delete it.</p> : (
          <ul>
            {rows.map((s) => (
              <li key={s.id} className="border-b border-line">
                <Link to={'/app/solve/' + s.id} className="flex items-center gap-3 py-2.5 hover:text-brand">
                  <span className="min-w-0 grow truncate">{s.objective || title(s.solver)}</span>
                  <span className="hidden shrink-0 text-[12px] text-muted sm:inline">{title(s.solver)}</span>
                  <Status status={VERDICTS[s.status]?.short ?? s.status} tone={verdictTone(s.status)} />
                  <span className="w-20 shrink-0 text-right text-[12px] text-muted">{ago(s.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Remote>
    </section>
  );
}

const asFile = (f: { name: string; content: string }) => new File([Uint8Array.from(atob(f.content), (c) => c.charCodeAt(0))], f.name);

function Form({ solvers, picked, from, drafted }: { solvers: SolverInfo[]; picked?: SolverInfo; from: string | null; drafted?: Drafted | null }) {
  const navigate = useNavigate();
  const [solver, setSolver] = useState(picked);
  const [objective, setObjective] = useState(drafted?.objective ?? '');
  const [files, setFiles] = useState<Record<string, File[]>>(drafted?.files ?? {});
  const [limits, setLimits] = useState<Record<string, string>>(() => asLimits(drafted?.constraints ?? []));
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [seed, setSeed] = useState(0);
  const [answer, setAnswer] = useState('');
  const [busy, setBusy] = useState(from ? 'open' : '');
  const [error, setError] = useState('');

  function fill(asked: SolveRequest) {
    const p = asked.problem;
    setSolver(solvers.find((s) => s.name === asked.solver));
    setObjective(p.objective);
    setFiles(Object.fromEntries(Object.entries(p.datasets).map(([role, names]) => [role, [names].flat().flatMap((n) => asked.files.filter((f) => f.name === n).slice(0, 1).map(asFile))])));
    setLimits(asLimits(p.constraints));
    setParams(p.parameters);
    setSeed(p.seed);
    setAnswer(p.answer ?? '');
  }
  async function load(what: string, get: () => Promise<SolveRequest>) {
    setBusy(what);
    setError('');
    try {
      fill(await get());
    } catch (e) {
      setError(message(e));
    }
    setBusy('');
  }
  const box = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (drafted) box.current?.scrollIntoView({ block: 'start' });
    if (from) solveRequest(from).then(fill, (e) => setError(message(e))).finally(() => setBusy(''));
    // Once, for the run this form was opened with.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!solver) return error ? <div className="mt-6"><Problem text={error} /></div> : <Loading label="Opening that problem" />;
  const missing = Object.entries(solver.datasets).filter(([role, d]) => d.required && !files[role]?.length).map(([role]) => role);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!solver) return;
    setBusy('solve');
    setError('');
    try {
      const sent: SolveRequest['files'] = [];
      const datasets: Record<string, string | string[]> = {};
      for (const [role, chosen] of Object.entries(files)) {
        if (!chosen.length || !solver.datasets[role]) continue;
        const names = await Promise.all(chosen.map(async (f) => ({ name: f.name, content: base64(new Uint8Array(await f.arrayBuffer())) })));
        for (const f of names) {
          // Two datasets may hold files of the same name.
          if (sent.some((s) => s.name === f.name)) f.name = `${role}-${f.name}`;
          sent.push(f);
        }
        datasets[role] = solver.datasets[role].folder ? names.map((f) => f.name) : names[0].name;
      }
      const { id } = await createSolve({
        solver: solver.name,
        problem: {
          objective: objective.trim(), datasets, seed,
          constraints: asConstraints(solver, limits), parameters: asParameters(params),
          ...(solver.answer && answer.trim() && { answer }),
        },
        files: sent,
      });
      navigate('/app/solve/' + id);
    } catch (e) {
      setError(message(e));
      setBusy('');
    }
  }

  return (
    <form ref={box} onSubmit={submit} className="mt-8 scroll-mt-4 rounded-[10px] border-2 border-ink bg-surface shadow-lift">
      <div className="flex flex-wrap items-center gap-3 border-b-[1.5px] border-ink px-4 py-3">
        <h3 className="serif grow text-[21px]">{title(solver.name)}</h3>
        {solver.steps.length > 0 && <Button size="sm" variant="outline" to={'/app/solve/build?flow=' + solver.name}>{solver.saved_here ? 'Change the flow' : 'Open the flow'}</Button>}
        {solver.written_here && <Button size="sm" variant="outline" to={'/app/solve/write?solver=' + solver.name}>Change the code</Button>}
        {!!solver.example && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => load('example', () => solverExample(solver.name))}>{busy === 'example' ? 'Loading' : 'Load the example'}</Button>}
      </div>
      {drafted && <p className="border-b border-line bg-lilac-wash px-4 py-2 text-[13px]">{drafted.note}</p>}
      <label className="block border-b border-line px-4 py-3">
        <span className="block text-[12.5px] font-semibold">What this is for</span>
        <input value={objective} onChange={(e) => setObjective(e.target.value)} maxLength={300} placeholder={solver.objective} className="serif mt-1 w-full bg-transparent text-[17px] outline-none placeholder:font-sans placeholder:text-[14px] placeholder:font-normal placeholder:text-muted" />
      </label>
      <fieldset className="px-4 pt-4">
        <legend className="sr-only">Files</legend>
        <ul className="grid gap-3 sm:grid-cols-2">
          {Object.entries(solver.datasets).sort(([, a], [, b]) => +b.required - +a.required).map(([role, d]) => {
            const chosen = files[role] ?? [];
            const put = (list: FileList | null) => list?.length && setFiles((f) => ({ ...f, [role]: d.folder ? [...list] : [list[0]] }));
            return (
              <li key={role} className={'rounded-[8px] border-[1.5px] p-3 ' + (chosen.length ? 'border-ink bg-lilac-wash' : 'border-dashed border-line-2')} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); put(e.dataTransfer.files); }}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="serif text-[16px]">{title(role)}</span>
                  <span className="text-[11.5px] text-muted">{d.required ? 'Needed' : 'Optional'}</span>
                </div>
                <p className="mt-0.5 text-[12.5px] text-ink-2">{d.description}</p>
                {d.columns.length > 0 && <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-ink-2">{d.columns.join(', ')}{d.optional_columns.length > 0 && <span className="text-muted"> and optionally {d.optional_columns.join(', ')}</span>}</p>}
                <div className="mt-2 flex items-center gap-2 text-[12.5px]">
                  <label className="flex cursor-pointer items-center gap-1.5 rounded-[4px] font-semibold text-brand underline focus-within:outline-2 focus-within:outline-brand">
                    <FileUp size={13} /> {chosen.length ? 'Replace' : d.folder ? 'Choose files' : 'Choose a file'}
                    <input type="file" multiple={d.folder} accept={d.folder ? undefined : '.csv,.txt,.json,.zip'} aria-label={`${title(role)} file`} className="sr-only" onChange={(e) => put(e.target.files)} />
                  </label>
                  <span className="min-w-0 truncate">{chosen.length === 1 ? chosen[0].name : chosen.length ? `${chosen.length} files` : ''}</span>
                  {chosen.length > 0 && <button type="button" aria-label={`Remove ${title(role)}`} onClick={() => setFiles((f) => ({ ...f, [role]: [] }))} className="ml-auto text-muted hover:text-ember"><X size={14} /></button>}
                </div>
              </li>
            );
          })}
        </ul>
      </fieldset>
      {Object.keys(solver.constraints).length > 0 && (
        <fieldset className="px-4">
          <legend className="serif pt-5 text-[16px]">Limits it must keep</legend>
          <Limits solver={solver} values={limits} onChange={setLimits} />
        </fieldset>
      )}
      {solver.answer && (
        <details className="px-4 pt-4" open={!!answer || undefined}>
          <summary className="cursor-pointer text-[13px] font-semibold">Check an answer you already have</summary>
          <label className="mt-2 block">
            <span className="block max-w-[75ch] text-[12.5px] text-ink-2">Paste the table that ChatGPT, another AI or a colleague gave you, or cells from a spreadsheet. {solver.answer.description.replaceAll('`', '')}</span>
            <span className="mt-1 block font-mono text-[11px] text-ink-2">{solver.answer.columns.join(', ')}{solver.answer.optional_columns.length > 0 && <span className="text-muted"> and optionally {solver.answer.optional_columns.join(', ')}</span>}</span>
            <textarea value={answer} onChange={(e) => setAnswer(e.target.value)} rows={6} maxLength={60000} spellCheck={false} aria-label="The answer to check" className="mt-2 w-full rounded-[8px] border-[1.5px] border-line-2 bg-surface p-3 font-mono text-[12px] outline-none focus:border-ink" />
          </label>
        </details>
      )}
      <details className="px-4 pt-4">
        <summary className="cursor-pointer text-[13px] font-semibold">Settings and what it leaves out</summary>
        <ul className="mt-2 grid gap-x-8 sm:grid-cols-2">
          <Settings solver={solver} values={params} onChange={setParams} />
          <li className="py-1.5"><label className="block"><span className="text-[12.5px]"><b className="font-semibold">Seed.</b> <span className="text-muted">The same seed gives the same random draws</span></span><input type="number" min={0} step={1} value={seed} onChange={(e) => setSeed(Math.max(0, Math.floor(+e.target.value || 0)))} className={input + ' num mt-1 block w-full'} /></label></li>
        </ul>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-2">{solver.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      </details>
      {Object.keys(solver.strategies ?? {}).length > 0 && (
        <details className="px-4 pt-3 text-[12.5px]">
          <summary className="cursor-pointer text-[13px] font-semibold">How it goes about it</summary>
          <Terms rows={solver.strategies!} />
          {solver.compared_with && <p className="mt-2 text-muted">The others are compared with the simplest: {solver.compared_with}.</p>}
          {Object.keys(solver.preferences ?? {}).length > 0 && <>
            <h3 className="mt-3 font-semibold">What it tries for, and gives up where it has to</h3>
            <Terms rows={solver.preferences!} />
          </>}
        </details>
      )}
      {solver.benchmark && (
        <details className="px-4 pt-3 text-[12.5px]">
          <summary className="cursor-pointer text-[13px] font-semibold">How it did in its benchmark</summary>
          <p className="mt-2 text-ink-2">Measured by its author on {solver.benchmark.about}{solver.benchmark.version === solver.version ? '' : ` (version ${solver.benchmark.version})`}</p>
          <dl className="mt-2 grid gap-x-8 sm:grid-cols-2">
            {Object.entries(solver.benchmark.summary).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 border-b border-line py-1"><dt className="text-ink-2">{title(k)}</dt><dd className="num text-right">{typeof v === 'boolean' ? (v ? 'yes' : 'no') : typeof v === 'number' ? v.toLocaleString('en', { maximumFractionDigits: 3 }) : (v ?? '-')}</dd></div>
            ))}
          </dl>
        </details>
      )}
      {error && <div className="px-4 pt-4"><Problem text={error} /></div>}
      <div className="mt-4 flex flex-wrap items-center justify-end gap-3 border-t-[1.5px] border-ink bg-paper px-4 py-3">
        <span className="mr-auto text-[12.5px] text-muted">{missing.length ? `Add ${missing.map((m) => title(m).toLowerCase()).join(' and ')} to start.` : 'It runs on this server, in a sandbox with no network.'}</span>
        <Button type="submit" disabled={!!busy || missing.length > 0}>{busy === 'solve' ? 'Starting' : solver.answer && answer.trim() ? 'Check the answer' : 'Solve'}</Button>
      </div>
    </form>
  );
}

/* ───────────────────────── One solve ───────────────────────── */

function Terms({ rows }: { rows: Record<string, string> }) {
  return <ul className="mt-2 space-y-1">{Object.entries(rows).map(([k, v]) => <li key={k}><b className="font-semibold">{title(k)}.</b> <span className="text-ink-2">{v.replaceAll('`', '')}</span></li>)}</ul>;
}

export function SolveRun() {
  const { id = '' } = useParams();
  const { org } = useOrg();
  return org === 'demo' ? <DemoRun id={id} /> : <LiveRun key={id} id={id} />;
}

function DemoRun({ id }: { id: string }) {
  const runs = useRemote(recorded);
  return (
    <Page wide>
      <Remote r={runs}>{(all) => {
        const run = all.find((s) => s.id === id);
        return run ? <Finished run={run} demo /> : <Empty title="That run is not in the demonstration." action={<Button to="/app/solve">See the recorded runs</Button>} />;
      }}</Remote>
    </Page>
  );
}

function LiveRun({ id }: { id: string }) {
  const [run, setRun] = useState<FullSolve | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let timer = 0;
    let gone = false;
    const look = async () => {
      let again = 2000;
      try {
        const found = await getSolve(id);
        if (gone) return;
        setRun(found);
        setError('');
        if (found.status !== 'running') return;
        again = 500;
      } catch (e) {
        if (gone) return;
        setError(message(e));
      }
      timer = window.setTimeout(look, again);
    };
    void look();
    return () => { gone = true; clearTimeout(timer); };
  }, [id]);
  if (!run) return <Page>{error ? <Problem text={error} /> : <Loading label="Opening the solve" />}</Page>;
  return <Page wide>{run.status === 'running' ? <Working run={run} /> : run.solver === 'discover' || run.solver === 'evolve' ? <Discovered key={run.id} run={run} found={run.result as unknown as Discovery | null} /> : <Finished run={run} />}</Page>;
}

const STEPS: Record<string, string> = { understand: 'Read the problem', inspect: 'Read and validated the files', baseline: 'Solved it the usual way, to compare', propose: 'Found candidates', verify: 'Checked them against the files', revise: 'Tried again', select: 'Chose one', methods: 'Looked for methods', write: 'Wrote the solver', check: 'Wrote the checker', test: 'Tested it', repair: 'Repaired it', end: 'Stopped early' };

export function Steps({ steps, running = false }: { steps: SolveStep[]; running?: boolean }) {
  return (
    <ol className="mt-3 border-l-2 border-ink">
      {steps.map((s, i) => (
        <li key={i} className="fade-in relative pb-3.5 pl-5">
          <span aria-hidden className="absolute top-1.5 -left-[6px] size-2.5 rounded-full border-2 border-ink bg-pop" />
          <span className="flex justify-between gap-3"><b className="font-semibold">{STEPS[s.step] ?? title(s.step)}</b><span className="num shrink-0 font-mono text-[11px] text-muted">{s.at_seconds.toFixed(2)} s</span></span>
          <span className="block text-[12.5px] text-ink-2">{s.detail}</span>
        </li>
      ))}
      {running && <li className="relative pl-5"><span aria-hidden className="absolute top-1.5 -left-[6px] size-2.5"><span className="pulse-ring absolute inset-0 rounded-full bg-brand" /><span className="absolute inset-0 rounded-full border-2 border-ink bg-brand" /></span><b className="font-semibold">Working</b></li>}
    </ol>
  );
}

function Working({ run }: { run: Solve & { steps: SolveStep[] } }) {
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState('');
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="mx-auto max-w-2xl py-6" role="status">
      <p className="text-[13px] text-muted">{title(run.solver)}</p>
      <h2 className="display mt-1 text-[clamp(1.8rem,4vw,2.6rem)]">{run.objective || 'Solving'}</h2>
      <div className="mt-4 flex items-center gap-4">
        <span className="num font-mono text-[13px]">{Math.max(0, Math.round((now - new Date(run.created_at).getTime()) / 1000))} s</span>
        <Button size="sm" variant="danger" onClick={() => cancelSolve(run.id).catch((e) => setError(message(e)))}><Square size={12} /> Cancel</Button>
      </div>
      {error && <div className="mt-3"><Problem text={error} /></div>}
      <div className="mt-6 text-[13.5px]"><Steps steps={run.steps} running /></div>
    </div>
  );
}

export function Checks({ checks }: { checks: SolveCheck[] }) {
  return (
    <ul>
      {checks.map((c, i) => (
        <li key={c.name + i} className="flex gap-2.5 border-b border-line py-2 last:border-0">
          <span className={'mt-0.5 grid size-5 shrink-0 place-items-center rounded-[4px] border-[1.5px] border-ink ' + (c.passed ? 'bg-pop text-pop-ink' : c.passed === false ? 'bg-ember-wash text-ember' : 'bg-surface text-muted')}>
            {c.passed ? <Check size={13} strokeWidth={3} aria-label="Passed" /> : c.passed === false ? <X size={13} strokeWidth={3} aria-label="Did not pass" /> : <CircleHelp size={12} aria-label="Not run" />}
          </span>
          <span className="min-w-0"><b className="font-semibold">{title(c.name)}</b>{!c.required && <span className="text-[11.5px] text-muted"> does not decide</span>}<span className="block text-[12.5px] break-words text-ink-2">{c.detail}</span></span>
        </li>
      ))}
    </ul>
  );
}

function Compare({ run, demo }: { run: FullSolve; demo: boolean }) {
  const result = run.result!;
  const { org } = useOrg();
  const [other, setOther] = useState<FullSolve | null>(null);
  const [error, setError] = useState('');
  const others = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listSolves().then((s) => s.filter((x) => x.solver === run.solver && x.id !== run.id && !['running', 'failed', 'cancelled'].includes(x.status)))), 0, run.id);
  const columns: [string, string, Metrics][] = [
    ...(Object.keys(result.baseline).length > 1 ? [[result.record.problem.answer ? 'Mycel' : 'Usual way', String(result.baseline.name), result.baseline] as [string, string, Metrics]] : []),
    ['This answer', String(result.metrics.candidate ?? ''), result.metrics],
    ...result.alternatives.map((a): [string, string, Metrics] => [title(a.name), a.checks.some((c) => c.required && !c.passed) ? 'did not pass its checks' : 'another option', a.metrics]),
    ...(other?.result ? [['Other solve', other.result.record.problem.constraints.join(', ') || ago(other.created_at), other.result.metrics] as [string, string, Metrics]] : []),
  ];
  const rows = Object.keys(result.metrics).filter((k) => k !== 'candidate' && k !== 'time_limited');
  if (!rows.length || (demo && columns.length === 1)) return null;
  return (
    <section>
      <div className="flex flex-wrap items-end justify-between gap-2 border-b-[1.5px] border-ink pb-1.5">
        <h3 className="serif text-[18px]">How it compares</h3>
        {others.state === 'ready' && others.data.length > 0 && (
          <label className="flex items-center gap-2 text-[12.5px]">Beside
            <select value={other?.id ?? ''} onChange={(e) => { setError(''); if (!e.target.value) setOther(null); else getSolve(e.target.value).then(setOther, (x) => setError(message(x))); }} className={input + ' h-7 max-w-56 text-[12.5px]'}>
              <option value="">no other solve</option>
              {others.data.map((s) => <option key={s.id} value={s.id}>{(s.objective || title(s.solver)).slice(0, 50)}, {ago(s.created_at)}</option>)}
            </select>
          </label>
        )}
      </div>
      {error && <Problem text={error} />}
      <div className="relative overflow-x-auto">
        <table className="num w-full text-left text-[13px]">
          <thead><tr><th className="py-2 pr-4"><span className="sr-only">Measure</span></th>{columns.map(([name, about], i) => <th key={name + i} className={'px-3 py-2 align-top font-semibold ' + (name === 'This answer' ? 'bg-pop text-pop-ink' : '')}>{name}<span className={'block max-w-44 text-[11.5px] font-normal ' + (name === 'This answer' ? '' : 'text-muted')}>{about}</span></th>)}</tr></thead>
          <tbody>
            {rows.map((k) => (
              <tr key={k} className="border-t border-line"><th scope="row" className="py-2 pr-4 font-medium">{title(k)}</th>{columns.map(([name, , m], i) => <td key={i} className={'px-3 py-2 whitespace-nowrap ' + (name === 'This answer' ? 'bg-pop font-semibold text-pop-ink' : '')}>{metricText(k, m[k])}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** What each limit is worth: the numbers that changed when it was moved. */
function Moved({ trials }: { trials: Trial[] }) {
  const measures = [...new Set(trials.flatMap((t) => Object.keys(t.change).filter((k) => t.change[k])))];
  const sign = (k: string, v?: number) => (v === undefined ? '' : v === 0 ? 'same' : (v > 0 ? '+' : '\u2212') + metricText(k, Math.abs(v)));
  return (
    <section role="status">
      <h3 className={heading}>What the answer depends on</h3>
      <p className="pt-2 text-[12.5px] text-muted">Each limit was moved a tenth both ways, or by one where it counts whole things, and the problem solved again with every check. The numbers are the difference from this answer.</p>
      <div className="relative overflow-x-auto">
        <table className="num w-full text-left text-[13px]">
          <thead><tr>{['Limit', 'Verdict', ...measures.map(title)].map((h) => <th key={h} className="py-2 pr-4 align-bottom text-[12px] font-semibold">{h}</th>)}</tr></thead>
          <tbody>{trials.map((t) => (
            <tr key={t.limit + t.tried} className="border-t border-line">
              <th scope="row" className="py-1.5 pr-4 font-medium whitespace-nowrap">{title(t.limit)} {t.tried.toLocaleString()}</th>
              <td className="py-1.5 pr-4 whitespace-nowrap">{VERDICTS[t.status]?.short ?? t.status}{t.time_limited && ', ran out of time'}</td>
              {measures.map((k) => <td key={k} className="py-1.5 pr-4 whitespace-nowrap">{sign(k, t.change[k])}</td>)}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  );
}

const SAYS = { verified: 'bg-pop text-pop-ink', estimate: 'bg-lilac-wash', assumption: 'bg-lilac-wash', uncertain: 'bg-amber-wash text-amber', unverified: 'bg-ember-wash text-ember' };

function Finished({ run, demo = false }: { run: FullSolve; demo?: boolean }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [again, setAgain] = useState<{ how: string; checks: SolveCheck[] } | null>(null);
  const [moved, setMoved] = useState<Trial[] | null>(null);
  const known = useRemote(() => (demo ? Promise.resolve([]) : listSolvers().then((s) => s.solvers)), 0);
  const result = run.result;
  const verdict = VERDICTS[run.status] ?? { short: run.status, long: run.status };
  const given = !!result?.record.problem.answer;
  // An audit's findings are listed above with their evidence; only what else it says is repeated here.
  const listed = JSON.stringify(result?.solution.findings ?? '');
  const says = result?.findings.filter((f) => !listed.includes(JSON.stringify(f.text.replace(/\.$/, '')).slice(1, -1))) ?? [];
  const failed = useMemo(() => result?.verification.filter((c) => c.required && !c.passed).length ?? 0, [result]);

  async function act(what: string, work: () => Promise<void>) {
    setBusy(what);
    setError('');
    try {
      await work();
    } catch (e) {
      setError(message(e));
    }
    setBusy('');
  }
  const recheck = (how: 'verify' | 'replay') => act(how, async () => setAgain({ how, checks: await recheckSolve(run.id, how) }));

  return (
    <div className="pb-12">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 py-4">
        <div className="min-w-0">
          <p className="text-[13px] text-muted">{title(run.solver)}{demo && <DemoNote className="ml-2">Recorded run</DemoNote>}</p>
          <h2 className="display mt-1 text-[clamp(1.8rem,4vw,2.8rem)]">{given && run.status === 'solved' ? <>The answer <em>passes</em></> : given && run.status === 'unverified' ? 'The answer is wrong' : run.status === 'solved' ? <>Solved, and <em>checked</em></> : verdict.long}</h2>
          {run.objective && <p className="mt-2 text-[14.5px] text-ink-2">{run.objective}</p>}
        </div>
        {!demo && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" to={`/app/solve?from=${run.id}`}>Change and run again</Button>
            {result && <Button size="sm" variant="quiet" href={`/api/solves/${run.id}/report`}><FileText size={13} /> Download the report</Button>}
            {result && <Button size="sm" variant="quiet" href={`/api/solves/${run.id}/notebook`}><NotebookText size={13} /> Download as a notebook</Button>}
            {result && <Button size="sm" variant="quiet" href={`/api/solves/${run.id}/bundle`}><Download size={13} /> Download the record</Button>}
            <Button size="sm" variant="danger" disabled={!!busy} onClick={() => window.confirm('Delete this solve and its files?') && act('delete', async () => { await deleteSolve(run.id); navigate('/app/solve'); })}><Trash2 size={13} /> Delete</Button>
          </div>
        )}
      </header>
      {error && <Problem text={error} />}
      {!result ? <p className="max-w-[70ch] text-[14px]">{run.error ?? 'It was ended before it had an answer.'}</p> : (
        <>
        {result.watch && !demo && <News solve={run.id} watch={result.watch} usable={run.status === 'solved'} />}
        <div className="mt-2 grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <div className="min-w-0 space-y-9">
            <p className="max-w-[75ch] text-[15px]">{result.summary}</p>
            {result.questions.length > 0 && <ul className="space-y-2">{result.questions.map((q) => <li key={q} className="border-l-4 border-brand pl-3 text-[14px]">{q}</li>)}</ul>}
            {!demo && !given && run.status === 'solved' && result.problems && known.state === 'ready' && known.data.some((s) => s.name === run.solver && Object.keys(s.detects ?? {}).length > 0) && <TakeIn solve={run.id} count={result.problems.length} />}
            <SolutionView solver={run.solver} solution={result.solution} outputs={known.state === 'ready' ? known.data.find((s) => s.name === run.solver)?.outputs : undefined} />
            <Compare run={run} demo={demo} />
            {moved && <Moved trials={moved} />}
            {!demo && !given && ['solved', 'infeasible'].includes(run.status) && <WhatIf id={run.id} />}
            {says.length > 0 && (
              <section>
                <h3 className={heading}>What it says, and how sure it is</h3>
                <ul>{says.map((f, i) => <li key={i} className="grid gap-x-4 border-b border-line py-2 last:border-0 sm:grid-cols-[6.5rem_1fr]"><span><span className={'rounded-[4px] border border-ink px-1.5 text-[11.5px] font-medium ' + SAYS[f.status]}>{f.status}</span></span><span className="text-[13.5px]">{f.text}</span></li>)}</ul>
              </section>
            )}
          </div>
          <aside className="space-y-8 text-[13.5px]">
            {result.verification.length > 0 && (
              <section>
                <h3 className={heading}>Checks</h3>
                <p className="pt-2 text-[12.5px] text-muted">{failed ? `${failed} of those that decide did not pass.` : 'Made from your files by separate code.'}</p>
                <Checks checks={result.verification} />
                {!demo && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button size="sm" variant="quiet" disabled={!!busy} onClick={() => recheck('verify')}><Check size={13} /> {busy === 'verify' ? 'Checking' : 'Check again'}</Button>
                    <Button size="sm" variant="quiet" disabled={!!busy} onClick={() => recheck('replay')}><RotateCw size={13} /> {busy === 'replay' ? 'Solving' : 'Solve again and compare'}</Button>
                    {result.record.problem.constraints.length > 0 && result.status !== 'needs_input' && <Button size="sm" variant="quiet" disabled={!!busy} onClick={() => act('move', async () => setMoved((await moveLimits(run.id)).trials))}><MoveHorizontal size={13} /> {busy === 'move' ? 'Solving, this can take minutes' : 'Move the limits'}</Button>}
                  </div>
                )}
                {again && <div role="status" className="mt-3 rounded-[8px] border-[1.5px] border-ink bg-surface px-3 py-1"><p className="pt-1 font-semibold">{again.how === 'verify' ? 'Checked again just now' : 'Solved again just now'}</p><Checks checks={again.checks} /></div>}
              </section>
            )}
            {!demo && !given && run.status === 'solved' && !result.watch && <KeepWatch id={run.id} name={run.objective || title(run.solver)} tables={Object.keys(result.record.inputs)} />}
            {!demo && !given && run.status === 'solved' && <SetChallenge id={run.id} name={run.objective || title(run.solver)} solver={run.solver} goals={Object.entries(result.metrics).filter(([, v]) => typeof v === 'number').map(([k]) => k)} />}
            <section><h3 className={heading}>What happened</h3><Steps steps={result.record.trace} /></section>
            <section>
              <h3 className={heading}>Record</h3>
              <dl className="mt-2 space-y-1.5 text-[12.5px]">
                {([
                  ['Limits', result.record.problem.constraints.join(', ') || 'none given'],
                  ['Seed', String(result.record.problem.seed)],
                  ['Time', `${result.record.seconds.toFixed(1)} s`],
                  ['AI tokens', String(result.record.model_tokens)],
                  ['Versions', [`solver ${result.record.solver_version}`, `mycel ${result.record.mycel_version}`, `Python ${result.record.python}`, ...Object.entries(result.record.libraries).map(([k, v]) => `${k} ${v}`)].join(', ')],
                ]).map(([k, v]) => <div key={k} className="grid grid-cols-[6.5rem_1fr] gap-2"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>)}
                {[...Object.entries(result.record.inputs).map(([role, i]) => [title(role), i.sha256]), ['Answer', result.record.solution_sha256]].map(([k, sum]) => <div key={k} className="grid grid-cols-[6.5rem_1fr] gap-2"><dt className="text-muted">{k}</dt><dd className="truncate font-mono text-[11px]" title={`SHA-256 ${sum}`}>{sum.slice(0, 24)}</dd></div>)}
              </dl>
            </section>
          </aside>
        </div>
        </>
      )}
    </div>
  );
}
