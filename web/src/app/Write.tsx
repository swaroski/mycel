/** Writes a solver: what it takes and promises as fields, how it works as code, and an example to try it on. */
import { Play, Plus, Trash2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Button, Empty } from '../components/ui';
import { createSolve, listSolvers, removeSaved, saveSolver, sketchSolver, solverExample, solverSource, type WrittenSolver } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { useOrg } from './data';
import { Page, Remote } from './Pages';
import { title } from './solve';
import { input } from './SolveFields';
import template from './solver.template.json';

export function SolverEditor() {
  const { org } = useOrg();
  const [params] = useSearchParams();
  const name = params.get('solver');
  const [draft, setDraft] = useState<WrittenSolver | null>(null);
  const found = useRemote(() => (org === 'demo' ? Promise.resolve(null) : Promise.all([listSolvers(), name ? solverSource(name) : template as WrittenSolver])), 0, org + name);
  return (
    <Page wide>
      <h2 className="display mt-4 text-[clamp(1.9rem,4.5vw,2.9rem)] sm:mt-8">Write a <em>solver</em></h2>
      <p className="mt-3 max-w-[62ch] text-[14.5px] text-ink-2">You start with one that works. Its code runs on your server without a network, and sees only the files of each run.</p>
      <div className="mt-8">
        {org === 'demo' ? <Empty title="Solvers are written on your own server." action={<Button to="/app/solve">See what the included ones do</Button>}>Switch to your local workspace to write one.</Empty> : (
          <Remote r={found} label="Looking for solvers">
            {(all) => (all?.[0].installed ? (
              <>
                {!name && <Describe onDraft={setDraft} />}
                {draft && <p role="status" className="mt-4 border-[1.5px] border-ink bg-pop px-3 py-2 text-[13px] text-pop-ink">A model wrote this draft, and its code has not run. Read it before you save it, above all check.py, which decides whether an answer is right.</p>}
                <div className="mt-6"><Editor key={(name ?? '') + JSON.stringify(draft?.files)} start={draft ?? all[1]} old={!!name} taken={all[0].solvers.map((s) => s.name)} /></div>
              </>
            ) : <Empty title="This server has no solvers yet." action={<Button to="/app/solve">See how to add them</Button>} />)}
          </Remote>
        )}
      </div>
    </Page>
  );
}

/** Has the model write a first draft from a description. */
function Describe({ onDraft }: { onDraft: (solver: WrittenSolver) => void }) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      onDraft(await sketchSolver(text, template as WrittenSolver));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setBusy(false);
  }
  return (
    <form onSubmit={submit} className="rounded-[10px] border-2 border-ink bg-lilac-wash p-4">
      <label className="block"><span className="serif text-[19px]">Describe it, and start from a draft</span>
        <textarea required value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} rows={3} placeholder="Which question it answers, what is in the files, and which limits it has to keep" className={input + ' mt-2 block h-auto w-full py-2 text-[14px]'} />
      </label>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2"><Button type="submit" size="sm" disabled={busy}>{busy ? 'Writing a draft' : 'Write a draft'}</Button><span className="text-[12.5px] text-ink-2">Your server's language model writes it. It replaces what is in the form below.</span></div>
      {error && <p role="alert" className="mt-3 text-[13px] text-ember">{error}</p>}
    </form>
  );
}

type Table = { role: string; description: string; columns: string; required: boolean; example: string };
type Limit = { name: string; about: string; example: string };
const word = (v: string) => v.toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^[^a-z]+/, '');
const list = (v: string) => v.split(',').map((c) => c.trim()).filter(Boolean);

/** The example is kept as JSON, which is YAML too. One written by hand elsewhere may not be. */
function readExample(files: Record<string, string>): { objective?: string; datasets?: Record<string, string>; constraints?: string[] } {
  try {
    return JSON.parse(files['example/problem.yaml'] ?? '{}');
  } catch {
    return {};
  }
}

function Editor({ start, old, taken }: { start: WrittenSolver; old: boolean; taken: string[] }) {
  const navigate = useNavigate();
  const m = start.manifest;
  const [example] = useState(() => readExample(start.files));
  const [name, setName] = useState(m.name);
  const [summary, setSummary] = useState(m.summary);
  const [limitations, setLimitations] = useState(m.limitations.join('\n'));
  const [tables, setTables] = useState<Table[]>(() => Object.entries(m.datasets).map(([role, d]) => ({ role, description: d.description, columns: d.columns.join(', '), required: d.required, example: start.files['example/' + example.datasets?.[role]] ?? '' })));
  const [limits, setLimits] = useState<Limit[]>(() => Object.entries(m.constraints).map(([n, about]) => ({ name: n, about, example: example.constraints?.find((c) => c.split(/[<>=\s]/)[0] === n)?.slice(n.length).trim() ?? '' })));
  const [objective, setObjective] = useState(example.objective ?? m.objective);
  const [code, setCode] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(start.files).filter(([f]) => f.endsWith('.py'))));
  const [open, setOpen] = useState('solver.py');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const field = input + ' mt-1 block w-full font-normal';
  const patch = <T,>(set: React.Dispatch<React.SetStateAction<T[]>>, i: number, next: Partial<T>) => set((all) => all.map((x, k) => (k === i ? { ...x, ...next } : x)));
  const twice = [tables.map((t) => t.role), limits.map((l) => l.name)].flatMap((names) => names.filter((n, i) => names.indexOf(n) !== i))[0];

  function whole(): WrittenSolver {
    const given = tables.filter((t) => t.example.trim());
    const cls = code['solver.py'].match(/^class\s+(\w+)\s*\(\s*(?:\w+\.)?Solver\s*\)/m)?.[1];
    const problem = { solver: name, objective, datasets: Object.fromEntries(given.map((t) => [t.role, t.role + '.csv'])), constraints: limits.filter((l) => l.example.trim()).map((l) => `${l.name} ${l.example.trim()}`) };
    return {
      manifest: { ...m, name, summary: summary.trim(), objective: summary.trim(), entry: cls ? 'solver:' + cls : m.entry, limitations: limitations.split('\n').map((l) => l.trim()).filter(Boolean),
        datasets: Object.fromEntries(tables.map((t) => [t.role, { ...m.datasets[t.role], optional_columns: m.datasets[t.role]?.optional_columns ?? [], description: t.description, columns: list(t.columns), required: t.required }])),
        constraints: Object.fromEntries(limits.map((l) => [l.name, l.about])) },
      files: { ...code, 'example/problem.yaml': JSON.stringify(problem, null, 2) + '\n', ...Object.fromEntries(given.map((t) => [`example/${t.role}.csv`, t.example.trimEnd() + '\n'])) },
    };
  }

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const run = ((e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null)?.value === 'run';
    if (!old && taken.includes(name)) return setError(`There is a solver called ${name} already. Give this one another name.`);
    if (twice) return setError(`Two tables or two limits are called ${twice}.`);
    setBusy(run ? 'run' : 'save');
    setError('');
    try {
      await saveSolver(whole());
      navigate(run ? '/app/solve/' + (await createSolve(await solverExample(name))).id : '/app/solve?solver=' + name);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy('');
    }
  }
  async function remove() {
    if (!window.confirm(`Delete the solver ${title(m.name)} and its code? Solves made with it stay, but cannot be checked again.`)) return;
    try {
      await removeSaved(m.name);
      navigate('/app/solve');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <form onSubmit={submit} className="pb-10">
      <Stages tables={tables.map((t) => t.role)} limits={limits.map((l) => l.name)} onOpen={setOpen} />
      <div className="mt-6 grid gap-4 sm:grid-cols-[16rem_1fr]">
        <label className="block text-[12.5px] font-semibold">Name<input required readOnly={old} value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^[^a-z]+/, ''))} minLength={2} maxLength={60} className={field + ' font-mono' + (old ? ' bg-sunk' : '')} /></label>
        <label className="block text-[12.5px] font-semibold">What it does<input required value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={400} className={field} /></label>
      </div>

      <Part name="What it takes" add="Add a table" onAdd={() => setTables([...tables, { role: '', description: '', columns: '', required: true, example: '' }])}>
        {tables.map((t, i) => (
          <li key={i} className="grid gap-3 border-b border-line py-3 last:border-0 sm:grid-cols-[10rem_1fr_1fr_auto]">
            <label className="text-[12.5px] font-semibold">Table<input required value={t.role} onChange={(e) => patch(setTables, i, { role: word(e.target.value) })} maxLength={40} className={field + ' font-mono'} /></label>
            <label className="text-[12.5px] font-semibold">What is in it<input required value={t.description} onChange={(e) => patch(setTables, i, { description: e.target.value })} className={field} /></label>
            <label className="text-[12.5px] font-semibold">Its columns, with commas<input value={t.columns} onChange={(e) => patch(setTables, i, { columns: e.target.value })} className={field + ' font-mono'} /></label>
            <Remove what={t.role || 'the table'} onClick={() => setTables(tables.filter((_, k) => k !== i))} />
            <label className="text-[12.5px] font-semibold sm:col-span-3">An example of it, as CSV<textarea value={t.example} onChange={(e) => patch(setTables, i, { example: e.target.value })} rows={Math.min(8, Math.max(3, t.example.split('\n').length))} spellCheck={false} className={area} /></label>
            <label className="flex items-center gap-2 text-[12.5px] sm:col-span-3"><input type="checkbox" checked={t.required} onChange={(e) => patch(setTables, i, { required: e.target.checked })} className="size-4 accent-brand" /> It cannot run without this table</label>
          </li>
        ))}
      </Part>

      <Part name="Limits it keeps" add="Add a limit" onAdd={() => setLimits([...limits, { name: '', about: '', example: '' }])}>
        {limits.map((l, i) => (
          <li key={i} className="grid gap-3 border-b border-line py-3 last:border-0 sm:grid-cols-[10rem_1fr_12rem_auto]">
            <label className="text-[12.5px] font-semibold">Limit<input required value={l.name} onChange={(e) => patch(setLimits, i, { name: word(e.target.value) })} maxLength={40} className={field + ' font-mono'} /></label>
            <label className="text-[12.5px] font-semibold">What it means<input required value={l.about} onChange={(e) => patch(setLimits, i, { about: e.target.value })} className={field} /></label>
            <label className="text-[12.5px] font-semibold">In the example<input value={l.example} onChange={(e) => patch(setLimits, i, { example: e.target.value })} pattern="\s*(<=|>=|==)\s*-?\d+(\.\d+)?%?\s*" title="Such as <= 100 or >= 95%" placeholder="<= 100" className={field + ' font-mono'} /></label>
            <Remove what={l.name || 'the limit'} onClick={() => setLimits(limits.filter((_, k) => k !== i))} />
          </li>
        ))}
      </Part>

      <h3 className="serif mt-8 text-[20px]">How it works</h3>
      <Code files={code} open={open} onOpen={setOpen} onChange={(file, text) => setCode({ ...code, [file]: text })} />

      <div className="mt-6 grid gap-4 sm:grid-cols-2">
        <label className="block text-[12.5px] font-semibold">The question in the example<input required value={objective} onChange={(e) => setObjective(e.target.value)} className={field} /></label>
        <label className="block text-[12.5px] font-semibold">What it cannot do, one per line<textarea value={limitations} onChange={(e) => setLimitations(e.target.value)} rows={2} className={input + ' mt-1 block h-auto w-full py-2 font-normal'} /></label>
      </div>

      {error && <p role="alert" className="mt-4 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] whitespace-pre-wrap text-ember">{error}</p>}
      <div className="mt-5 flex flex-wrap justify-end gap-3">
        {old && <Button variant="ghost" onClick={remove} className="mr-auto"><Trash2 size={14} /> Delete the solver</Button>}
        <Button type="submit" variant="outline" disabled={!!busy}>{busy === 'save' ? 'Loading it once' : 'Save'}</Button>
        <Button type="submit" value="run" disabled={!!busy}><Play size={14} /> {busy === 'run' ? 'Loading it once' : 'Save and solve the example'}</Button>
      </div>
    </form>
  );
}

const area = 'mt-1 block w-full resize-y rounded-[6px] border-[1.5px] border-ink bg-surface p-2.5 font-mono text-[12.5px] font-normal leading-[1.55] whitespace-pre outline-none focus-visible:outline-2 focus-visible:outline-brand';

function Part({ name, add, onAdd, children }: { name: string; add: string; onAdd: () => void; children: React.ReactNode }) {
  return (
    <section className="mt-6 rounded-[10px] border-2 border-ink bg-surface shadow-lift">
      <h3 className="serif border-b-[1.5px] border-ink px-4 py-2.5 text-[19px]">{name}</h3>
      <ul className="px-4">{children}</ul>
      <button type="button" onClick={onAdd} className="flex items-center gap-2 px-4 py-3 text-[13px] font-semibold"><Plus size={15} aria-hidden /> {add}</button>
    </section>
  );
}

const Remove = ({ what, onClick }: { what: string; onClick: () => void }) => <button type="button" onClick={onClick} aria-label={`Remove ${what}`} className="self-end pb-2 text-muted hover:text-ember sm:justify-self-end"><Trash2 size={16} /></button>;

const ABOUT: Record<string, string> = { 'solver.py': 'Reads the files, finds an answer and describes it.', 'check.py': 'Judges the answer from the files. It should share no code with solver.py.', 'model.py': 'More room for the search.' };

function Code({ files, open, onOpen, onChange }: { files: Record<string, string>; open: string; onOpen: (f: string) => void; onChange: (file: string, text: string) => void }) {
  const id = useId();
  const [line, setLine] = useState(1);
  const text = files[open] ?? '';
  /** A new line starts where the one before it did, one step further after a colon. */
  function enter(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
    const at = e.currentTarget.selectionStart;
    const before = text.slice(text.lastIndexOf('\n', at - 1) + 1, at);
    const space = before.match(/^ */)![0] + (/:\s*$/.test(before) ? '    ' : '');
    if (!space) return;
    e.preventDefault();
    // Typed in, not set, so that undo still works.
    document.execCommand('insertText', false, '\n' + space);
  }
  return (
    <div className="mt-2 rounded-[10px] border-2 border-ink bg-surface">
      <div className="flex flex-wrap items-center gap-2 border-b-[1.5px] border-ink px-3 py-2">
        {['solver.py', 'check.py', 'model.py'].map((f) => <button key={f} type="button" aria-pressed={open === f} onClick={() => onOpen(f)} className={'rounded-[4px] border-[1.5px] px-2.5 py-1 font-mono text-[12.5px] ' + (open === f ? 'border-ink bg-pop font-semibold text-pop-ink' : 'border-line')}>{f}{files[f] === undefined && ' +'}</button>)}
        <span className="num ml-auto text-[12px] text-muted">Line {line}</span>
      </div>
      <label htmlFor={id} className="block px-3 pt-2 text-[12.5px] text-ink-2">{ABOUT[open]}</label>
      <textarea id={id} key={open} value={text} onChange={(e) => onChange(open, e.target.value)} onKeyDown={enter} onSelect={(e) => setLine(e.currentTarget.value.slice(0, e.currentTarget.selectionStart).split('\n').length)} rows={24} spellCheck={false} autoCapitalize="off" autoCorrect="off" className={area + ' m-3 !w-[calc(100%-1.5rem)]'} />
    </div>
  );
}

/** The way from the files to a checked answer, and the function of the code behind each stage. */
function Stages({ tables, limits, onOpen }: { tables: string[]; limits: string[]; onOpen: (file: string) => void }) {
  const stages = [['Read', 'prepare', 'solver.py'], ['By hand', 'baseline', 'solver.py'], ['Search', 'propose', 'solver.py'], ['Check', 'check', 'check.py'], ['Tell', 'describe', 'solver.py']];
  return (
    <div className="rounded-[10px] border-2 border-ink bg-paper p-4">
      <p className="text-[12.5px]"><span className="font-semibold">Takes</span> <span className="font-mono">{[...tables, ...limits].filter(Boolean).join(', ') || 'nothing yet'}</span></p>
      <ol className="mt-3 flex flex-wrap gap-y-3">
        {stages.map(([name, fn, file], i) => (
          <li key={fn} className="flex items-center">
            {i > 0 && <span aria-hidden className="h-[3px] w-5 bg-brand sm:w-8" />}
            <button type="button" onClick={() => onOpen(file)} className={'rounded-[8px] border-2 border-ink px-3 py-1.5 text-left shadow-lift ' + (file === 'check.py' ? 'bg-pop text-pop-ink' : 'bg-surface')}><b className="block text-[14px] font-semibold">{i + 1}. {name}</b><span className="font-mono text-[11.5px]">{fn}, {file}</span></button>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-[12.5px] text-ink-2">When no answer passes the check, the search runs again and sees what failed.</p>
    </div>
  );
}
