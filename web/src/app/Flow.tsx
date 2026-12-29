/** Joins solvers into a flow: what one step makes can be what the next one takes. The result is saved as a solver of its own. */
import { Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Button, Empty } from '../components/ui';
import { listSolvers, removeSaved, saveFlow, type FlowStep, type SolverInfo } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { useOrg } from './data';
import { Page, Remote } from './Pages';
import { title } from './solve';
import { asConstraints, asLimits, asParameters, input, Limits, Settings } from './SolveFields';

type Draft = Omit<FlowStep, 'constraints'> & { limits: Record<string, string> };
const madeBy = (source: string) => (source.includes('.') ? source.split('.')[0] : '');

export function FlowBuilder() {
  const { org } = useOrg();
  const solvers = useRemote(() => (org === 'demo' ? Promise.resolve(null) : listSolvers()), 0, org);
  const [params] = useSearchParams();
  const name = params.get('flow');
  return (
    <Page wide>
      <h2 className="display mt-4 text-[clamp(1.9rem,4.5vw,2.9rem)] sm:mt-8">Join solvers into a <em>flow</em></h2>
      <p className="mt-3 max-w-[62ch] text-[14.5px] text-ink-2">Every step is checked by its own code, and a step only starts when the one before it held. A saved flow is a solver like the others, for you and for your agents.</p>
      <div className="mt-8">
        {org === 'demo' ? <Empty title="Flows are built on your own server." action={<Button to="/app/solve/demo-flow">See a recorded run of one</Button>}>Switch to your local workspace to build one.</Empty> : (
          <Remote r={solvers} label="Looking for solvers">
            {(found) => (found?.installed ? <Editor key={name ?? ''} solvers={found.solvers.filter((s) => !s.missing && !s.steps.length)} old={found.solvers.find((s) => s.name === name && (s.steps.length > 0 || s.saved_here))} /> : <Empty title="This server has no solvers yet." action={<Button to="/app/solve">See how to add them</Button>} />)}
          </Remote>
        )}
      </div>
    </Page>
  );
}

function Editor({ solvers, old }: { solvers: SolverInfo[]; old?: SolverInfo }) {
  const navigate = useNavigate();
  const [name, setName] = useState(old?.name ?? '');
  const [summary, setSummary] = useState(old?.summary ?? '');
  const [steps, setSteps] = useState<Draft[]>(() => old?.steps.map(({ constraints, ...s }) => ({ ...s, limits: asLimits(constraints) })) ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const info = (s: Draft) => solvers.find((x) => x.name === s.solver)!;
  const change = (i: number, next: Partial<Draft>) => setSteps((all) => all.map((s, k) => (k === i ? { ...s, ...next } : s)));



  function add(solver: string) {
    const picked = solvers.find((s) => s.name === solver)!;
    const word = solver.split('-')[0];
    const free = [word, ...Array.from({ length: 9 }, (_, i) => word + (i + 2))].find((n) => !steps.some((s) => s.name === n))!;
    setSteps([...steps, { name: free, solver, datasets: Object.fromEntries(Object.entries(picked.datasets).filter(([, d]) => d.required).map(([role]) => [role, role])), columns: {}, limits: {}, parameters: {} }]);
  }
  /** Later steps lose what they took from this one, and get a file in its place. */
  function drop(i: number) {
    const gone = steps[i].name;
    setSteps(steps.filter((_, k) => k !== i).map((s) => ({ ...s, datasets: Object.fromEntries(Object.entries(s.datasets).map(([role, from]) => [role, madeBy(from) === gone ? role : from])), columns: Object.fromEntries(Object.entries(s.columns).filter(([role]) => madeBy(s.datasets[role]) !== gone)) })));
  }
  function rename(i: number, to: string) {
    const from = steps[i].name;
    setSteps(steps.map((s, k) => ({ ...s, name: k === i ? to : s.name, datasets: Object.fromEntries(Object.entries(s.datasets).map(([role, source]) => [role, k > i && madeBy(source) === from ? `${to}.${source.split('.')[1]}` : source])) })));
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await saveFlow({ name, summary: summary.trim(), steps: steps.map(({ limits, ...s }) => ({ ...s, columns: Object.fromEntries(Object.entries(s.columns).filter(([role, c]) => madeBy(s.datasets[role] ?? '') && Object.keys(c).length)), parameters: asParameters(s.parameters), constraints: asConstraints(info({ ...s, limits }), limits) })) });
      navigate('/app/solve?solver=' + name);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  async function remove() {
    if (!old || !window.confirm(`Delete the flow ${title(old.name)}? Solves made with it stay, but cannot be checked again.`)) return;
    try {
      await removeSaved(old.name);
      navigate('/app/solve');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  if (old?.missing || steps.some((s) => !info(s))) return (
    <Empty title="This flow cannot run here." action={old?.saved_here && <Button variant="outline" onClick={remove}><Trash2 size={14} /> Delete the flow</Button>}>{old?.missing}{error}</Empty>
  );

  return (
    <form onSubmit={submit} className="pb-10">
      <div className="grid gap-4 sm:grid-cols-[16rem_1fr]">
        <label className="block text-[12.5px] font-semibold">Name<input required value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^[^a-z]+/, ''))} minLength={2} maxLength={60} placeholder="clean-and-place" className={input + ' mt-1 block w-full font-mono font-normal'} /></label>
        <label className="block text-[12.5px] font-semibold">What it does<input required value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={400} placeholder="Cleans the list of villages, then chooses where to open clinics." className={input + ' mt-1 block w-full font-normal'} /></label>
      </div>
      {steps.length > 0 && <Graph steps={steps} />}
      <ol className="mt-6 space-y-5">
        {steps.map((s, i) => <StepCard key={i} step={s} solver={info(s)} at={i} earlier={steps.slice(0, i).map((x) => ({ name: x.name, solver: info(x) }))} onChange={(next) => change(i, next)} onRename={(to) => rename(i, to)} onRemove={() => drop(i)} />)}
      </ol>
      {steps.length < 8 && (
        <label className="mt-5 flex flex-wrap items-center gap-3 rounded-[10px] border-2 border-dashed border-ink px-4 py-3 text-[13.5px] font-semibold"><Plus size={16} aria-hidden /> Add a step
          <select value="" onChange={(e) => add(e.target.value)} className={input + ' font-normal'}><option value="" disabled>Choose a solver</option>{solvers.map((x) => <option key={x.name} value={x.name}>{title(x.name)}</option>)}</select>
        </label>
      )}
      {error && <p role="alert" className="mt-4 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
      <div className="mt-5 flex flex-wrap justify-end gap-3">
        {old?.saved_here && <Button variant="ghost" onClick={remove} className="mr-auto"><Trash2 size={14} /> Delete the flow</Button>}
        <Button type="submit" disabled={busy || steps.length === 0}>{busy ? 'Checking' : 'Save the flow'}</Button>
      </div>
    </form>
  );
}

function StepCard({ step, solver, at, earlier, onChange, onRename, onRemove }: { step: Draft; solver: SolverInfo; at: number; earlier: { name: string; solver: SolverInfo }[]; onChange: (s: Partial<Draft>) => void; onRename: (name: string) => void; onRemove: () => void }) {
  return (
    <li className="rounded-[10px] border-2 border-ink bg-surface shadow-lift">
      <div className="flex flex-wrap items-center gap-3 border-b-[1.5px] border-ink px-4 py-2.5">
        <span className="num grid size-7 place-items-center rounded-[4px] border-[1.5px] border-ink bg-pop font-semibold text-pop-ink">{at + 1}</span>
        <h3 className="serif grow text-[19px]">{title(solver.name)}</h3>
        <label className="flex items-center gap-2 text-[12.5px]">Called<input required value={step.name} onChange={(e) => onRename(e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, '').replace(/^[^a-z]+/, ''))} maxLength={20} className={input + ' w-32 font-mono'} /></label>
        <button type="button" onClick={onRemove} aria-label={`Remove step ${at + 1}, ${step.name}`} className="text-muted hover:text-ember"><Trash2 size={16} /></button>
      </div>
      <fieldset className="px-4 pt-3">
        <legend className="sr-only">What {step.name} takes</legend>
        <ul>
          {Object.entries(solver.datasets).sort(([, a], [, b]) => +b.required - +a.required).map(([role, d]) => {
            const from = step.datasets[role];
            const kind = from === undefined ? '' : madeBy(from) ? from : 'file';
            const table = earlier.find((e) => e.name === madeBy(from ?? ''))?.solver.outputs[from?.split('.')[1] ?? ''];
            const set = (source: string | undefined) => { const { [role]: _, ...rest } = step.datasets; const { [role]: __, ...columns } = step.columns; onChange({ datasets: source === undefined ? rest : { ...rest, [role]: source }, columns }); };
            const lacking = table ? d.columns.filter((c) => !table.columns.length || !table.columns.includes(c)) : [];
            return (
              <li key={role} className="border-b border-line py-2.5 last:border-0">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
                  <span className="min-w-0 grow basis-64"><b className="font-semibold">{title(role)}</b> <span className="text-[12.5px] text-muted">{d.columns.join(', ')}</span></span>
                  <label className="text-[12.5px]"><span className="sr-only">{title(role)} comes from</span>
                    <select value={kind} onChange={(e) => set(e.target.value === 'file' ? role : e.target.value || undefined)} className={input}>
                      {!d.required && <option value="">leave it out</option>}
                      <option value="file">{d.folder ? 'files' : 'a file'} given for each run</option>
                      {!d.folder && earlier.flatMap((e) => Object.keys(e.solver.outputs).map((t) => <option key={e.name + t} value={`${e.name}.${t}`}>{t} from {e.name}</option>))}
                    </select>
                  </label>
                  {kind === 'file' && <label className="flex items-center gap-2 text-[12.5px]">called<input required value={from} onChange={(e) => onChange({ datasets: { ...step.datasets, [role]: e.target.value.toLowerCase().replace(/[^a-z_]+/g, '_') } })} pattern="[a-z][a-z_]*" title="Small letters and underscores" maxLength={40} className={input + ' w-36 font-mono'} /></label>}
                </div>
                {table && <p className="mt-1 text-[12.5px] text-ink-2">{table.description}</p>}
                {lacking.length > 0 && (
                  <details className="mt-1.5" open={!!table?.columns.length}>
                    <summary className="cursor-pointer text-[12.5px] font-semibold">{table?.columns.length ? `Say which columns hold ${lacking.join(', ')}` : 'Columns with other names'}</summary>
                    <ul className="mt-1.5 flex flex-wrap gap-3">
                      {lacking.map((c) => {
                        const pick = (v: string) => { const { [c]: _, ...rest } = step.columns[role] ?? {}; onChange({ columns: { ...step.columns, [role]: v ? { ...rest, [c]: v } : rest } }); };
                        const value = step.columns[role]?.[c] ?? '';
                        return <li key={c}><label className="flex items-center gap-2 font-mono text-[12px]">{c} is{table?.columns.length ? <select required value={value} onChange={(e) => pick(e.target.value)} className={input}><option value="">choose</option>{table.columns.map((o) => <option key={o}>{o}</option>)}</select> : <input value={value} onChange={(e) => pick(e.target.value.trim().toLowerCase())} placeholder={c} className={input + ' w-32'} />}</label></li>;
                      })}
                    </ul>
                  </details>
                )}
              </li>
            );
          })}
        </ul>
      </fieldset>
      <details className="border-t border-line px-4 py-3">
        <summary className="cursor-pointer text-[13px] font-semibold">Limits and settings of this step</summary>
        {Object.keys(solver.constraints).length > 0 && <Limits solver={solver} values={step.limits} onChange={(limits) => onChange({ limits })} />}
        <ul className="mt-2 grid gap-x-8 sm:grid-cols-2"><Settings solver={solver} values={step.parameters} onChange={(parameters) => onChange({ parameters })} /></ul>
      </details>
    </li>
  );
}

const [W, H, GAP, ROW] = [168, 50, 76, 68];

/** The flow as boxes and lines, files on the left. The cards below hold the same and are where it is changed. */
function Graph({ steps }: { steps: Draft[] }) {
  const files = [...new Set(steps.flatMap((s) => Object.values(s.datasets).filter((d) => d && !madeBy(d))))];
  const depth = new Map<string, number>();
  for (const s of steps) depth.set(s.name, 1 + Math.max(0, ...Object.values(s.datasets).map((d) => depth.get(madeBy(d)) ?? 0)));
  // A file is drawn just left of the first step that reads it.
  const column = (file: string) => Math.min(...steps.filter((s) => Object.values(s.datasets).includes(file)).map((s) => depth.get(s.name)!)) - 1;
  const rows = new Map<number, number>();
  const put = (c: number) => { const r = rows.get(c) ?? 0; rows.set(c, r + 1); return { x: 10 + c * (W + GAP), y: 10 + r * ROW }; };
  const at = new Map<string, { x: number; y: number }>();
  for (const s of steps) at.set(s.name + '.', put(depth.get(s.name)!));
  for (const f of files) at.set(f, put(column(f)));
  const wide = 20 + (Math.max(...depth.values()) + 1) * (W + GAP) - GAP;
  const high = 10 + Math.max(...rows.values()) * ROW;
  const says = steps.map((s) => `${s.name} takes ${Object.values(s.datasets).join(' and ') || 'nothing yet'}`).join('. ');
  return (
    <div className="mt-6 overflow-x-auto rounded-[10px] border-2 border-ink bg-paper">
      <svg viewBox={`0 0 ${wide} ${high}`} style={{ width: wide, minWidth: Math.min(wide, 640), maxWidth: '100%' }} className="mx-auto block" role="img" aria-label={`The flow. ${says}.`}>
        {steps.flatMap((s) => Object.entries(s.datasets).map(([role, d]) => {
          const [a, b] = [at.get(madeBy(d) ? madeBy(d) + '.' : d), at.get(s.name + '.')!];
          if (!a) return null;
          const [x0, y0, x1, y1] = [a.x + W, a.y + H / 2, b.x, b.y + H / 2];
          return <path key={s.name + role} d={`M${x0} ${y0} C${x0 + GAP / 2} ${y0} ${x1 - GAP / 2} ${y1} ${x1} ${y1}`} fill="none" strokeWidth={madeBy(d) ? 3 : 1.5} className={madeBy(d) ? 'stroke-brand' : 'stroke-ink'} />;
        }))}
        {files.map((f) => { const p = at.get(f)!; return <g key={f}><rect x={p.x} y={p.y} width={W} height={H} rx={25} className="fill-surface stroke-ink" strokeWidth={1.5} /><text x={p.x + W / 2} y={p.y + H / 2 + 4} textAnchor="middle" className="fill-ink font-mono text-[12px]">{f.length > 20 ? f.slice(0, 19) + '…' : f}</text></g>; })}
        {steps.map((s, i) => { const p = at.get(s.name + '.')!; return <g key={i}><rect x={p.x + 3} y={p.y + 3} width={W} height={H} rx={8} className="fill-ink" /><rect x={p.x} y={p.y} width={W} height={H} rx={8} className="fill-pop stroke-ink" strokeWidth={2} /><text x={p.x + 12} y={p.y + 21} className="fill-pop-ink text-[14px] font-semibold">{i + 1}. {s.name}</text><text x={p.x + 12} y={p.y + 38} className="fill-pop-ink text-[11.5px]">{title(s.solver)}</text></g>; })}
      </svg>
    </div>
  );
}
