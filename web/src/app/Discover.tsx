/** Has a model make a solver for a question none of the others answers, and shows how its tests went. */
import { FilePen, Sparkles, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button } from '../components/ui';
import { deleteSolve, discover, type Discovery, type Solve } from '../lib/api';
import { SolutionView } from './Solution';
import { Checks, Problem, Steps } from './Solve';
import { input } from './SolveFields';
import { title, VERDICTS } from './solve';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Starts the search and opens its page. */
function useDiscover() {
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const start = async (text: string, answers?: { question: string; answer: string }[]) => {
    setBusy(true);
    setError('');
    try {
      navigate('/app/solve/' + (await discover(text, answers)).id);
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  };
  return { busy, error, start };
}

export function DiscoverButton({ text }: { text: string }) {
  const { busy, error, start } = useDiscover();
  return (
    <>
      <Button size="sm" variant="outline" disabled={busy || !text.trim()} onClick={() => start(text.trim())}><Sparkles size={14} /> {busy ? 'Starting' : 'Make a new solver for it'}</Button>
      {error && <Problem text={error} />}
    </>
  );
}

export function Discover() {
  const [text, setText] = useState('');
  const { busy, error, start } = useDiscover();
  return (
    <form onSubmit={(e) => { e.preventDefault(); void start(text.trim()); }} className="rounded-[10px] border-2 border-ink bg-lilac-wash p-4">
      <label className="block"><span className="serif text-[19px]">Describe the question, and have a solver made</span>
        <textarea required value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} rows={3} placeholder="I have 40 hectares, limited water, five possible crops and a $50,000 budget. What should I plant over the next five years?" className={input + ' mt-2 block h-auto w-full py-2 text-[14px]'} />
      </label>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2"><Button type="submit" size="sm" disabled={busy || !text.trim()}><Sparkles size={14} /> {busy ? 'Starting' : 'Make a solver'}</Button><span className="text-[12.5px] text-ink-2">Your server's language model asks for what is missing, writes the solver and repairs it until its tests pass. This takes a few minutes, and nothing is saved until you say so.</span></div>
      {error && <div className="mt-3"><Problem text={error} /></div>}
    </form>
  );
}

function Questions({ text, missing }: { text: string; missing: NonNullable<Discovery['missing']> }) {
  const [said, setSaid] = useState<string[]>(missing.map(() => ''));
  const { busy, error, start } = useDiscover();
  return (
    <form onSubmit={(e) => { e.preventDefault(); void start(text, missing.map((m, i) => ({ question: m.question, answer: said[i].trim() || `I do not know. Assume this: ${m.assumption}` }))); }}>
      <p className="max-w-[70ch] text-[15px]">These facts change the answer, and only you have them. Where you leave a field empty, the assumption below it is used.</p>
      <ol className="mt-5 space-y-5">
        {missing.map((m, i) => (
          <li key={i} className="border-l-4 border-brand pl-4">
            <label className="block text-[14.5px] font-semibold">{m.question}
              <textarea value={said[i]} onChange={(e) => setSaid(said.map((s, k) => (k === i ? e.target.value : s)))} maxLength={2000} rows={2} aria-describedby={'assumed' + i} className={input + ' mt-1.5 block h-auto w-full py-2 text-[14px] font-normal'} />
            </label>
            <p id={'assumed' + i} className="mt-1 text-[12.5px] text-ink-2">Otherwise: {m.assumption}</p>
          </li>
        ))}
      </ol>
      <div className="mt-6"><Button type="submit" disabled={busy}><Sparkles size={15} /> {busy ? 'Starting' : 'Make the solver'}</Button></div>
      {error && <div className="mt-3"><Problem text={error} /></div>}
    </form>
  );
}

const List = ({ name, rows }: { name: string; rows?: string[] }) => (rows?.length ? <section><h3 className={heading}>{name}</h3><ul className="mt-2 space-y-1.5">{rows.map((r) => <li key={r} className="border-l-2 border-line pl-3">{r}</li>)}</ul></section> : null);

export function Discovered({ run, found }: { run: Solve; found: Discovery | null }) {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const failed = found?.checks?.filter((c) => c.required && c.passed === false).length ?? 0;
  const invented = run.solver === 'evolve';
  const again = found?.missing || invented ? undefined : <DiscoverButton text={run.objective} />;
  return (
    <div className="pb-12">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4 py-4">
        <div className="min-w-0">
          <p className="text-[13px] text-muted">{invented ? 'A method for a challenge' : 'New solver'}{found?.written && <>: <span className="font-mono">{found.written.manifest.name}</span></>}</p>
          <h2 className="display mt-1 text-[clamp(1.8rem,4vw,2.8rem)]">{(VERDICTS[run.status] ?? { long: run.status }).long}</h2>
          <p className="mt-2 max-w-[75ch] text-[14.5px] text-ink-2">{run.objective}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {found?.written && <Button size="sm" to={'/app/solve/write?made=' + run.id}><FilePen size={13} /> Read the code and save it</Button>}
          <Button size="sm" variant="danger" onClick={() => window.confirm('Delete this and the solver it made?') && deleteSolve(run.id).then(() => navigate('/app/solve'), (e) => setError(message(e)))}><Trash2 size={13} /> Delete</Button>
        </div>
      </header>
      {error && <Problem text={error} />}
      {!found && <div className="space-y-4"><p className="max-w-[70ch] text-[14px]">{run.error ?? 'It was ended before it had a solver.'}</p>{again}</div>}
      {found?.existing && <div className="space-y-4"><p className="max-w-[70ch] text-[15px]">{title(found.existing)} answers this question.</p><Button to={'/app/solve?solver=' + found.existing}>Open {title(found.existing)}</Button></div>}
      {found && !found.existing && (
        <div className="mt-2 grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <div className="min-w-0 space-y-9">
            {found.missing && <Questions text={run.objective} missing={found.missing} />}
            {found.written && (
              <>
                <p className="border-[1.5px] border-ink bg-lilac-wash px-3 py-2 text-[13.5px]">{found.ended ? `The work ended early: ${found.ended}. ` : failed ? `It still fails ${failed} of its tests, so do not rely on its answers yet. ` : ''}{invented ? <>The answer below is for the problem of the challenge. <Link to="/app/solve#challenges" className="font-semibold underline underline-offset-4">See how it compares</Link></> : 'The answer below is for an example. Numbers you did not give are invented. After you save the solver, use it with your own files.'}</p>
                {found.answer?.summary && <p className="max-w-[75ch] text-[15px]">{found.answer.summary}</p>}
                {found.answer && <SolutionView solver={found.written.manifest.name} solution={found.answer.solution} />}
              </>
            )}
            {found.written && <div className="text-[13.5px]"><List name="What it leaves out" rows={found.written.manifest.limitations} /></div>}
          </div>
          <aside className="space-y-8 text-[13.5px]">
            {!!found.checks?.length && <section><h3 className={heading}>Tests</h3><Checks checks={found.checks} /></section>}
            <List name="What it decides" rows={found.plan.decisions} />
            {!!found.plan.methods?.length && <section><h3 className={heading}>Methods that fit</h3><ul className="mt-2 space-y-2">{found.plan.methods.map((m) => <li key={m.name}><b className="font-semibold">{title(m.name)}.</b> <span className="text-ink-2">{m.why}</span></li>)}</ul></section>}
            <List name="Taken for granted" rows={found.plan.assumptions} />
            <section><h3 className={heading}>What happened</h3><Steps steps={found.trace} />{found.dollars !== null && <p className="text-[12.5px] text-muted">The model cost ${found.dollars.toFixed(2)}.</p>}</section>
          </aside>
        </div>
      )}
    </div>
  );
}
