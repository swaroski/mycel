import { Check, CircleHelp, Download, FileUp, RotateCw, Square, Trash2, X } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Button, DemoNote, Empty, Loading, Status } from '../components/ui';
import {
  cancelSolve, createSolve, deleteSolve, getSolve, listSolves, listSolvers, recheckSolve, solveRequest, solverExample,
  type FullSolve, type Metrics, type Solve, type SolveCheck, type SolveRequest, type SolveStep, type SolverInfo,
} from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useOrg } from './data';
import { base64, Page, Remote } from './Pages';
import { SolutionView } from './Solution';
import recorded from './solve.recorded.json';
import { VERDICTS, metricText, title, verdictTone } from './solve';

const RECORDED = recorded as unknown as FullSolve[];
const input = 'h-9 rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 text-[13px] outline-none placeholder:text-muted';
const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

function Problem({ text }: { text: string }) {
  return <p role="alert" className="border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p>;
}

/* ───────────────────────── Start ───────────────────────── */

export function Solvers() {
  const { org } = useOrg();
  const solvers = useRemote(() => (org === 'demo' ? Promise.resolve(null) : listSolvers()), 0, org);
  const [params, setParams] = useSearchParams();
  const from = params.get('from');
  const picked = params.get('solver');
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
                  <ul className="overflow-hidden rounded-[10px] border-2 border-ink bg-surface">
                    {found.solvers.map((s) => (
                      <li key={s.name} className="border-b-[1.5px] border-ink last:border-0">
                        <button
                          type="button"
                          aria-pressed={s === current}
                          disabled={!!s.missing}
                          onClick={() => setParams({ solver: s.name }, { replace: true })}
                          className={'grid w-full gap-x-6 gap-y-1 px-4 py-3.5 text-left sm:grid-cols-[14rem_1fr] ' + (s === current ? 'bg-brand text-brand-ink' : 'hover:bg-lilac-wash disabled:opacity-60')}
                        >
                          <span className="serif text-[19px] leading-tight">{title(s.name)}</span>
                          <span className="text-[13px]">{s.summary}{s.missing && <span className="mt-1 block font-mono text-[11.5px]">Cannot run here: {s.missing}</span>}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                  {(current || from) && <Form key={(from ?? '') + (current?.name ?? '')} solvers={found.solvers} picked={current} from={from} />}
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

function Recorded() {
  return (
    <>
      <DemoNote>Real runs of the four examples, recorded on 2026-12-29</DemoNote>
      <ul className="mt-3 overflow-hidden rounded-[10px] border-2 border-ink bg-surface">
        {RECORDED.map((s) => (
          <li key={s.id} className="border-b-[1.5px] border-ink last:border-0">
            <Link to={'/app/solve/' + s.id} className="grid gap-x-6 gap-y-1 px-4 py-3.5 hover:bg-lilac-wash sm:grid-cols-[14rem_1fr]">
              <span className="serif text-[19px] leading-tight">{title(s.solver)}</span>
              <span className="text-[13px]">{s.result!.summary}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[13px] text-muted">To solve your own files, switch to your local workspace.</p>
    </>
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
/** The comparison a constraint takes, read from its description. */
const sign = (about: string) => about.match(/`(>=|<=|==)`/)?.[1] ?? '>=';

function Form({ solvers, picked, from }: { solvers: SolverInfo[]; picked?: SolverInfo; from: string | null }) {
  const navigate = useNavigate();
  const [solver, setSolver] = useState(picked);
  const [objective, setObjective] = useState('');
  const [files, setFiles] = useState<Record<string, File[]>>({});
  const [limits, setLimits] = useState<Record<string, string>>({});
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [seed, setSeed] = useState(0);
  const [busy, setBusy] = useState(from ? 'open' : '');
  const [error, setError] = useState('');

  function fill(asked: SolveRequest) {
    const p = asked.problem;
    setSolver(solvers.find((s) => s.name === asked.solver));
    setObjective(p.objective);
    setFiles(Object.fromEntries(Object.entries(p.datasets).map(([role, names]) => [role, [names].flat().flatMap((n) => asked.files.filter((f) => f.name === n).slice(0, 1).map(asFile))])));
    setLimits(Object.fromEntries(p.constraints.map((c) => { const [, name, value] = c.match(/^\s*(\w+)\s*[<>=]=\s*(.+?)\s*$/) ?? []; return [name, value]; })));
    setParams(p.parameters);
    setSeed(p.seed);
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
  useEffect(() => {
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
          constraints: Object.entries(limits).filter(([, v]) => v.trim()).map(([name, v]) => `${name} ${sign(solver.constraints[name] ?? '')} ${v.trim()}`),
          parameters: Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)),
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
    <form onSubmit={submit} className="mt-8 rounded-[10px] border-2 border-ink bg-surface shadow-lift">
      <div className="flex flex-wrap items-center gap-3 border-b-[1.5px] border-ink px-4 py-3">
        <h3 className="serif grow text-[21px]">{title(solver.name)}</h3>
        {!!solver.example && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => load('example', () => solverExample(solver.name))}>{busy === 'example' ? 'Loading' : 'Load the example'}</Button>}
      </div>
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
                    <input type="file" multiple={d.folder} accept={d.folder ? undefined : '.csv,.txt'} aria-label={`${title(role)} file`} className="sr-only" onChange={(e) => put(e.target.files)} />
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
          <ul className="mt-1">
            {Object.entries(solver.constraints).map(([name, about]) => (
              <li key={name} className="border-b border-line py-2 last:border-0">
                <label className="flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className="min-w-0 grow basis-60"><b className="font-semibold">{title(name)}</b> <span className="text-[12.5px] text-muted">{about.replace(/,? ?`[<>=]=`/, '')}</span></span>
                  <span className="flex items-center gap-2"><span className="font-mono text-[12px] text-muted">{{ '>=': 'at least', '<=': 'at most', '==': 'exactly' }[sign(about)]}</span>
                    <input value={limits[name] ?? ''} onChange={(e) => setLimits((l) => ({ ...l, [name]: e.target.value }))} pattern="\s*-?\d+(\.\d+)?\s*%?\s*" title="A number, or a percentage such as 95%" className={input + ' num w-28'} /></span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      <details className="px-4 pt-4">
        <summary className="cursor-pointer text-[13px] font-semibold">Settings and what it leaves out</summary>
        <ul className="mt-2 grid gap-x-8 sm:grid-cols-2">
          {Object.entries(solver.parameters).map(([name, spec]) => {
            const kind = spec.anyOf?.find((k) => k.type !== 'null') ?? spec;
            const set = (v: unknown) => setParams((p) => ({ ...p, [name]: v }));
            const value = String(params[name] ?? '');
            return (
              <li key={name} className="py-1.5">
                <label className="block">
                  <span className="text-[12.5px]"><b className="font-semibold">{title(name)}.</b> <span className="text-muted">{spec.description}</span></span>
                  {spec.enum ? <select value={value || String(spec.default ?? '')} onChange={(e) => set(e.target.value)} className={input + ' mt-1 block w-full'}>{spec.enum.map((o) => <option key={o}>{o}</option>)}</select>
                    : kind.type === 'integer' || kind.type === 'number' ? <input type="number" step={kind.type === 'integer' ? 1 : 'any'} value={value} placeholder={String(spec.default ?? '')} onChange={(e) => set(e.target.value === '' ? '' : +e.target.value)} className={input + ' num mt-1 block w-full'} />
                      : <input type={kind.format === 'date' ? 'date' : 'text'} value={value} onChange={(e) => set(e.target.value)} className={input + ' mt-1 block w-full'} />}
                </label>
              </li>
            );
          })}
          <li className="py-1.5"><label className="block"><span className="text-[12.5px]"><b className="font-semibold">Seed.</b> <span className="text-muted">The same seed gives the same random draws</span></span><input type="number" min={0} step={1} value={seed} onChange={(e) => setSeed(Math.max(0, Math.floor(+e.target.value || 0)))} className={input + ' num mt-1 block w-full'} /></label></li>
        </ul>
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-2">{solver.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      </details>
      {error && <div className="px-4 pt-4"><Problem text={error} /></div>}
      <div className="mt-4 flex flex-wrap items-center justify-end gap-3 border-t-[1.5px] border-ink bg-paper px-4 py-3">
        <span className="mr-auto text-[12.5px] text-muted">{missing.length ? `Add ${missing.map((m) => title(m).toLowerCase()).join(' and ')} to start.` : 'It runs on this server, in a sandbox with no network.'}</span>
        <Button type="submit" disabled={!!busy || missing.length > 0}>{busy === 'solve' ? 'Starting' : 'Solve'}</Button>
      </div>
    </form>
  );
}

/* ───────────────────────── One solve ───────────────────────── */

export function SolveRun() {
  const { id = '' } = useParams();
  const { org } = useOrg();
  return org === 'demo' ? <DemoRun id={id} /> : <LiveRun key={id} id={id} />;
}

function DemoRun({ id }: { id: string }) {
  const run = RECORDED.find((s) => s.id === id);
  return <Page wide>{run ? <Finished run={run} demo /> : <Empty title="That run is not in the demonstration." action={<Button to="/app/solve">See the recorded runs</Button>} />}</Page>;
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
  return <Page wide>{run.status === 'running' ? <Working run={run} /> : <Finished run={run} />}</Page>;
}

const STEPS: Record<string, string> = { understand: 'Read the problem', inspect: 'Read and validated the files', baseline: 'Solved it the usual way, to compare', propose: 'Found candidates', verify: 'Checked them against the files', revise: 'Tried again', select: 'Chose one' };

function Steps({ steps, running = false }: { steps: SolveStep[]; running?: boolean }) {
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

function Checks({ checks }: { checks: SolveCheck[] }) {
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

function Compare({ run }: { run: FullSolve }) {
  const result = run.result!;
  const { org } = useOrg();
  const [other, setOther] = useState<FullSolve | null>(null);
  const [error, setError] = useState('');
  const others = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listSolves().then((s) => s.filter((x) => x.solver === run.solver && x.id !== run.id && !['running', 'failed', 'cancelled'].includes(x.status)))), 0, run.id);
  const columns: [string, string, Metrics][] = [
    ...(result.baseline.name ? [['Usual way', String(result.baseline.name), result.baseline] as [string, string, Metrics]] : []),
    ['This answer', String(result.metrics.candidate ?? ''), result.metrics],
    ...result.alternatives.map((a): [string, string, Metrics] => [title(a.name), a.checks.some((c) => c.required && !c.passed) ? 'did not pass its checks' : 'another option', a.metrics]),
    ...(other?.result ? [['Other solve', other.result.record.problem.constraints.join(', ') || ago(other.created_at), other.result.metrics] as [string, string, Metrics]] : []),
  ];
  const rows = Object.keys(result.metrics).filter((k) => k !== 'candidate' && k !== 'time_limited');
  if (!rows.length) return null;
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

const SAYS = { verified: 'bg-pop text-pop-ink', estimate: 'bg-lilac-wash', assumption: 'bg-lilac-wash', uncertain: 'bg-amber-wash text-amber', unverified: 'bg-ember-wash text-ember' };

function Finished({ run, demo = false }: { run: FullSolve; demo?: boolean }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [again, setAgain] = useState<{ how: string; checks: SolveCheck[] } | null>(null);
  const result = run.result;
  const verdict = VERDICTS[run.status] ?? { short: run.status, long: run.status };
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
          <h2 className="display mt-1 text-[clamp(1.8rem,4vw,2.8rem)]">{run.status === 'solved' ? <>Solved, and <em>checked</em></> : verdict.long}</h2>
          {run.objective && <p className="mt-2 text-[14.5px] text-ink-2">{run.objective}</p>}
        </div>
        {!demo && (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" to={`/app/solve?from=${run.id}`}>Change and run again</Button>
            {result && <Button size="sm" variant="quiet" href={`/api/solves/${run.id}/bundle`}><Download size={13} /> Download the record</Button>}
            <Button size="sm" variant="danger" disabled={!!busy} onClick={() => window.confirm('Delete this solve and its files?') && act('delete', async () => { await deleteSolve(run.id); navigate('/app/solve'); })}><Trash2 size={13} /> Delete</Button>
          </div>
        )}
      </header>
      {error && <Problem text={error} />}
      {!result ? <p className="max-w-[70ch] text-[14px]">{run.error ?? 'It was ended before it had an answer.'}</p> : (
        <div className="mt-2 grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <div className="min-w-0 space-y-9">
            <p className="max-w-[75ch] text-[15px]">{result.summary}</p>
            {result.questions.length > 0 && <ul className="space-y-2">{result.questions.map((q) => <li key={q} className="border-l-4 border-brand pl-3 text-[14px]">{q}</li>)}</ul>}
            <SolutionView solver={run.solver} solution={result.solution} />
            <Compare run={run} />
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
                  </div>
                )}
                {again && <div role="status" className="mt-3 rounded-[8px] border-[1.5px] border-ink bg-surface px-3 py-1"><p className="pt-1 font-semibold">{again.how === 'verify' ? 'Checked again just now' : 'Solved again just now'}</p><Checks checks={again.checks} /></div>}
              </section>
            )}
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
                ]).map(([k, v]) => <div key={k} className="grid grid-cols-[5rem_1fr] gap-2"><dt className="text-muted">{k}</dt><dd>{v}</dd></div>)}
                {[...Object.entries(result.record.inputs).map(([role, i]) => [title(role), i.sha256]), ['Answer', result.record.solution_sha256]].map(([k, sum]) => <div key={k} className="grid grid-cols-[5rem_1fr] gap-2"><dt className="text-muted">{k}</dt><dd className="truncate font-mono text-[11px]" title={`SHA-256 ${sum}`}>{sum.slice(0, 24)}</dd></div>)}
              </dl>
            </section>
          </aside>
        </div>
      )}
    </div>
  );
}
