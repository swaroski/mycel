/** A first look at a business: its files, what each of them can answer, and the checks that fit. */
import { Check, FileUp } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, DemoNote, Empty } from '../components/ui';
import { createSolve, getSolve, listSolvers, solverExample, trackProblems, type Pack, type SolverInfo } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { useOrg } from './data';
import { tablesIn, type Loaded } from './files';
import { matches, renamed } from './match';
import { base64, Page, Remote } from './Pages';
import { title } from './solve';
import { input } from './SolveFields';

/** For one dataset: the file, and which of its columns stands for each that the solver reads. */
interface Role { role: string; file: string | null; columns: Record<string, string>; lacks: string[]; required: boolean }
interface Done { state: 'running' | 'done' | 'asked' | 'failed'; text: string; solve?: string; found?: number }

const plain = (c: string) => c.trim().toLowerCase().replace(/[\s-]+/g, '_');
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function Checkup() {
  const { org } = useOrg();
  const known = useRemote(() => (org === 'demo' ? Promise.resolve(null) : listSolvers()), 0, org);
  return (
    <Page wide>
      <h2 className="display mt-3 text-[clamp(2rem,5vw,3.4rem)] sm:mt-6">What is going wrong <em>right now</em></h2>
      <p className="mt-3 max-w-[64ch] text-[14.5px] text-ink-2">Give Mycel the exports you have. It shows which questions they can answer, runs those checks, and keeps what it finds as problems to deal with.</p>
      {org === 'demo' ? <div className="mt-6"><DemoNote>This needs your own workspace. The problems in this demonstration came from such a check.</DemoNote></div> : (
        <Remote r={known} label="Opening the checks">{(k) => (k?.installed && k.packs?.length ? <Desk packs={k.packs} solvers={k.solvers} /> : <div className="mt-8"><Empty title="This server has no solvers yet.">The README says how to install them.</Empty></div>)}</Remote>
      )}
    </Page>
  );
}

function Desk({ packs, solvers }: { packs: Pack[]; solvers: SolverInfo[] }) {
  const [off, setOff] = useState<string[]>([]);
  const [files, setFiles] = useState<Loaded[]>([]);
  /** By solver, role and column: the column of the file that a person chose for it. */
  const [mapped, setMapped] = useState<Record<string, string>>({});
  const [done, setDone] = useState<Record<string, Done>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function add(list: FileList | null) {
    if (!list?.length) return;
    setError('');
    try {
      const read = (await Promise.all([...list].map(async (f) => { const t = await tablesIn(f.name, new Uint8Array(await f.arrayBuffer())); return t.length ? t : [{ name: f.name, columns: [], rows: 0, text: '' }]; }))).flat();
      const empty = read.filter((t) => !t.rows || t.columns.length < 2);
      if (empty.length) setError(`${empty.map((t) => t.name).join(', ')} holds no table with heads and rows.`);
      setFiles((had) => [...had.filter((h) => !read.some((r) => r.name === h.name)), ...read.filter((t) => !empty.includes(t))].slice(0, 50));
      setDone({});
    } catch (e) {
      setError(message(e));
    }
  }

  const chosen = packs.filter((p) => !off.includes(p.name));
  // Two departments may ask one solver. It runs once.
  const asked = new Set<string>();
  const plan = chosen.map((pack) => ({ pack, rows: pack.checks.filter((c) => !asked.has(c.solver) && asked.add(c.solver)).flatMap((c) => { const s = solvers.find((x) => x.name === c.solver); return s ? [{ ...c, s, roles: rolesOf(s, files, mapped) }] : []; }) }));
  const ready = plan.flatMap((p) => p.rows).filter((r) => !r.s.missing && r.roles.every((x) => x.file ? !x.lacks.length : !x.required));

  async function run(solver: string, send: () => Promise<{ id: string }>) {
    const say = (d: Done) => setDone((had) => ({ ...had, [solver]: d }));
    say({ state: 'running', text: 'Checking' });
    try {
      const { id } = await send();
      let got = await getSolve(id);
      while (got.status === 'running') {
        await new Promise((r) => setTimeout(r, 700));
        got = await getSolve(id);
      }
      const r = got.result;
      if (got.status === 'solved') {
        await trackProblems(id);
        say({ state: 'done', text: r?.summary ?? '', solve: id, found: r?.problems?.length ?? 0 });
      } else if (r?.questions?.length) say({ state: 'asked', text: r.questions.join(' '), solve: id });
      else say({ state: 'failed', text: r?.summary ?? 'It ended without an answer.', solve: id });
    } catch (e) {
      say({ state: 'failed', text: message(e) });
    }
  }

  async function all() {
    setBusy(true);
    setDone({});
    for (const r of ready) {
      await run(r.solver, () => {
        const sent: { name: string; content: string }[] = [], datasets: Record<string, string> = {};
        for (const x of r.roles) {
          const file = files.find((f) => f.name === x.file);
          if (!file) continue;
          const names = Object.fromEntries(Object.entries(x.columns).map(([want, has]) => [has, want]));
          datasets[x.role] = `${x.role}.csv`;
          sent.push({ name: `${x.role}.csv`, content: base64(new TextEncoder().encode(renamed(file.text, names))) });
        }
        return createSolve({ solver: r.solver, problem: { objective: r.asks, datasets, constraints: [], parameters: {}, seed: 0 }, files: sent });
      });
    }
    setBusy(false);
  }
  async function examples() {
    setBusy(true);
    setDone({});
    for (const r of plan.flatMap((p) => p.rows).filter((x) => !x.s.missing)) await run(r.solver, async () => createSolve(await solverExample(r.solver)));
    setBusy(false);
  }
  const ends = Object.values(done);
  const found = ends.reduce((n, d) => n + (d.found ?? 0), 0);

  return (
    <div className="pb-14">
      <fieldset className="mt-6"><legend className="text-[13px] font-semibold">Departments to look at</legend>
        <div className="mt-2 flex flex-wrap gap-2">{packs.map((p) => { const on = !off.includes(p.name); return <label key={p.name} title={p.about} className={'flex cursor-pointer items-center gap-1.5 rounded-[6px] border-[1.5px] border-ink px-3 py-1.5 text-[13.5px] font-medium focus-within:outline-2 focus-within:outline-brand ' + (on ? 'bg-brand text-brand-ink' : 'bg-surface')}><input type="checkbox" className="sr-only" checked={on} disabled={busy} onChange={() => setOff(on ? [...off, p.name] : off.filter((n) => n !== p.name))} />{on && <Check size={13} />}{p.title}</label>; })}</div>
      </fieldset>

      <section aria-label="Your files" className="mt-5 rounded-[10px] border-2 border-dashed border-ink p-5" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); if (!busy) void add(e.dataTransfer.files); }}>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <label className="flex cursor-pointer items-center gap-2 rounded-[4px] text-[15px] font-semibold text-brand underline underline-offset-4 focus-within:outline-2 focus-within:outline-brand"><FileUp size={16} /> {files.length ? 'Add more files' : 'Choose Excel or CSV files, or drop them here'}<input type="file" multiple accept=".xlsx,.xlsm,.csv,.txt,.tsv" disabled={busy} className="sr-only" onChange={(e) => { void add(e.target.files); e.target.value = ''; }} /></label>
          {!files.length && <Button size="sm" variant="outline" disabled={busy} onClick={() => void examples()}>Try it with made-up files</Button>}
          {files.length > 0 && <span className="sm:ml-auto"><Button disabled={busy || !ready.length} onClick={() => void all()}>{busy ? 'Checking' : ready.length ? `Run ${ready.length} ${ready.length === 1 ? 'check' : 'checks'}` : 'No check has all it needs yet'}</Button></span>}
        </div>
        {files.length > 0 && <ul className="mt-3 flex flex-wrap gap-2 text-[12.5px]">{files.map((f) => <li key={f.name} className="flex items-center gap-2 rounded-[6px] bg-lilac-wash px-2 py-1"><b className="font-semibold">{f.name}</b>{f.rows.toLocaleString('en-US')} rows<button type="button" disabled={busy} className="underline" onClick={() => { setFiles(files.filter((x) => x !== f)); setDone({}); }}>remove<span className="sr-only"> {f.name}</span></button></li>)}</ul>}
        {error && <p role="alert" className="mt-2 text-[13px] font-semibold text-ember">{error}</p>}
      </section>

      <div role="status">{!busy && ends.length > 0 && (
        <div className="mt-6 flex flex-wrap items-center justify-between gap-4 rounded-[10px] border-2 border-ink bg-pop p-4 text-pop-ink">
          <p><span className="display block text-[26px]">{found ? `${found} ${found === 1 ? 'problem' : 'problems'} found` : 'Nothing was found'}</span><span className="text-[13px]">{ends.filter((d) => d.state === 'done').length} checks ran to the end{ends.some((d) => d.state !== 'done') && `, and ${ends.filter((d) => d.state !== 'done').length} did not. Their rows say why`}.</span></p>
          {found > 0 && <span className="flex gap-2"><Button to="/app/problems">Open the problems</Button><Button to="/app/map" variant="outline">See who is behind them</Button></span>}
        </div>)}</div>

      {plan.map(({ pack, rows }) => rows.length > 0 && (
        <section key={pack.name} className="mt-8">
          <h3 className="serif border-b-[1.5px] border-ink pb-1.5 text-[19px]">{pack.title}</h3>
          <ul>{rows.map((r) => <Row key={r.solver} asks={r.asks} s={r.s} roles={r.roles} files={files} done={done[r.solver]} choose={(role, want, has) => setMapped({ ...mapped, [`${r.solver}|${role}|${want}`]: has })} />)}</ul>
        </section>
      ))}
    </div>
  );
}

/** Which file fits each dataset of a solver, with what a person chose by hand put in. */
function rolesOf(s: SolverInfo, files: Loaded[], mapped: Record<string, string>): Role[] {
  const fit = matches(files, [s])[0]?.files ?? {};
  return Object.entries(s.datasets).filter(([, d]) => !d.folder).map(([role, d]) => {
    const picked = mapped[`${s.name}|${role}|`];
    const name = picked === undefined ? fit[role] : picked;
    const file = files.find((f) => f.name === name);
    if (!file) return { role, file: null, columns: {}, lacks: [], required: d.required };
    const columns: Record<string, string> = {};
    for (const c of [...d.columns, ...d.optional_columns]) {
      const own = mapped[`${s.name}|${role}|${c}`];
      if (own && file.columns.includes(own)) columns[c] = own;
      else if (file.columns.includes(plain(c))) columns[c] = plain(c);
    }
    return { role, file: file.name, columns, lacks: d.columns.filter((c) => !columns[c]), required: d.required };
  });
}

function Row({ asks, s, roles, files, done, choose }: { asks: string; s: SolverInfo; roles: Role[]; files: Loaded[]; done?: Done; choose: (role: string, want: string, has: string) => void }) {
  const open = roles.filter((r) => (r.file ? r.lacks.length : r.required));
  const field = input + ' h-8 max-w-52';
  return (
    <li className="grid gap-x-8 gap-y-2 border-b border-line py-3.5 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
      <div><p className="text-[15px] font-medium">{asks}</p><p className="text-[12.5px] text-muted">{title(s.name)}</p></div>
      <div className="text-[13px]">
        {s.missing ? <p>It cannot run on this server: {s.missing}</p> : done ? (
          <p className={done.state === 'failed' ? 'text-ember' : ''}><b className="font-semibold">{done.state === 'running' ? 'Checking' : done.state === 'done' ? (done.found ? `${done.found} ${done.found === 1 ? 'problem' : 'problems'}. ` : 'Nothing found. ') : done.state === 'asked' ? 'It needs something else. ' : 'It failed. '}</b>{done.state !== 'running' && done.text} {done.solve && <Link to={'/app/solve/' + done.solve} className="font-semibold underline underline-offset-4">See the check</Link>}</p>
        ) : !files.length ? <p className="text-ink-2">Needs {roles.filter((r) => r.required).map((r) => `${title(r.role).toLowerCase()} (${s.datasets[r.role].columns.join(', ')})`).join(', and ')}</p> : (
          <>
            {!open.length && <p className="font-semibold text-brand"><Check size={13} className="mr-1 inline" />Ready, with {roles.filter((r) => r.file).map((r) => r.file).join(' and ')}</p>}
            {open.map((r) => (
              <div key={r.role} className="mb-2 last:mb-0">
                <label className="flex flex-wrap items-center gap-2"><span><b className="font-semibold">{title(r.role)}</b>{!r.file && ` needs ${s.datasets[r.role].columns.join(', ')}`}</span>
                  <select className={field} value={r.file ?? ''} onChange={(e) => choose(r.role, '', e.target.value)}><option value="">no file yet</option>{files.map((f) => <option key={f.name}>{f.name}</option>)}</select></label>
                {r.lacks.map((c) => <label key={c} className="mt-1 flex items-center gap-2"><span className="w-36 truncate font-mono text-[12px]">{c}</span><span className="text-muted">is</span><select className={field} value="" onChange={(e) => choose(r.role, c, e.target.value)}><option value="">choose a column</option>{files.find((f) => f.name === r.file)!.columns.filter((x) => !Object.values(r.columns).includes(x)).map((x) => <option key={x}>{x}</option>)}</select></label>)}
              </div>
            ))}
          </>
        )}
      </div>
    </li>
  );
}
