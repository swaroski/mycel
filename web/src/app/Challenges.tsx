/** Challenges: solvers compete on changed versions of a problem, and another solver judges every answer. */
import { Download, Sparkles, Trash2, Trophy } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button } from '../components/ui';
import { enterChallenge, evolveChallenge, listChallenges, listSolvers, removeChallenge, setChallenge, type Challenge, type SolverInfo } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { input } from './SolveFields';
import { title } from './solve';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const percent = (share: number) => (Math.abs(share) * 100).toLocaleString('en-US', { maximumFractionDigits: 2 }) + '%';
const Problem = ({ text }: { text: string }) => (text ? <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p> : null);

/** On a finished solve: lets other solvers compete on problems like it. */
export function SetChallenge({ id, name, solver, goals }: { id: string; name: string; solver: string; goals: string[] }) {
  const known = useRemote(listSolvers, 0);
  const navigate = useNavigate();
  const [goal, setGoal] = useState(goals[0] ?? '');
  const [better, setBetter] = useState<'lower' | 'higher'>('lower');
  const [anonymous, setAnonymous] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Only a solver that can read an answer from elsewhere can judge one.
  if (!goals.length || known.state !== 'ready' || !known.data.solvers.find((s) => s.name === solver)?.answer) return null;
  const go = (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setChallenge(id, name.slice(0, 200), goal, better, anonymous).then(() => navigate('/app/solve#challenges'), (x) => { setError(message(x)); setBusy(false); });
  };
  return (
    <section>
      <h3 className={heading}>Set it as a challenge</h3>
      <p className="mt-2 text-[12.5px] text-ink-2">Other solvers get changed versions of this problem that they have not seen. This solver judges their answers.</p>
      <form onSubmit={go} className="mt-3 flex flex-wrap items-end gap-2 text-[12.5px]">
        <label className="font-semibold">Best is the<select value={better} onChange={(e) => setBetter(e.target.value as 'lower' | 'higher')} className={input + ' mt-1 block'}><option value="lower">lowest</option><option value="higher">highest</option></select></label>
        <label className="min-w-0 grow font-semibold">Number<select value={goal} onChange={(e) => setGoal(e.target.value)} className={input + ' mt-1 block w-full'}>{goals.map((g) => <option key={g} value={g}>{title(g)}</option>)}</select></label>
        <label className="flex w-full items-start gap-2 py-1"><input type="checkbox" checked={anonymous} onChange={(e) => setAnonymous(e.target.checked)} className="mt-0.5 accent-brand" /> Replace the names in the tables, so that I can hand the problem to others</label>
        <Button type="submit" size="sm" variant="outline" disabled={busy}><Trophy size={13} /> {busy ? 'Drawing the problems' : 'Set the challenge'}</Button>
      </form>
      <Problem text={error} />
    </section>
  );
}

function Board({ c, solvers, onChange }: { c: Challenge; solvers: SolverInfo[]; onChange: () => void }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const act = (what: string, work: Promise<unknown>) => {
    setBusy(what);
    setError('');
    work.then(onChange, (e) => setError(message(e))).finally(() => setBusy(''));
  };
  // Those that read the same tables come first. Any other would only ask for what it needs.
  const judge = solvers.find((s) => s.name === c.judge);
  const fits = solvers.filter((s) => !s.missing && Object.entries(s.datasets).every(([role, d]) => !d.required || judge?.datasets[role]));
  return (
    <li className="rounded-[10px] border-2 border-ink bg-surface">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-b-[1.5px] border-ink px-4 py-3">
        <h4 className="serif min-w-0 text-[18px]">{c.title}</h4>
        <p className="text-[12.5px] text-muted">{c.problems} hidden problems. The {c.better === 'lower' ? 'lowest' : 'highest'} {title(c.goal).toLowerCase()} wins. {title(c.judge)} judges.</p>
        {c.names && <p className="w-full text-[12.5px] text-ink-2">{c.names}</p>}
      </div>
      <div className="overflow-x-auto px-4">
        <table className="w-full min-w-[34rem] text-left text-[13px]">
          <thead><tr className="text-[12px] text-muted"><th scope="col" className="py-2 font-normal">Solver</th><th scope="col" className="font-normal">Passed</th><th scope="col" className="font-normal">Against {title(c.judge).toLowerCase()}</th><th scope="col" className="font-normal">Same twice</th><th scope="col" className="text-right font-normal">Seconds</th></tr></thead>
          <tbody>
            {c.entries.map((e) => (
              <tr key={e.solver + e.version} className="border-t border-line align-top">
                <th scope="row" className="py-2 pr-3 font-semibold">{title(e.solver)} <span className="font-normal text-muted">{e.version}</span>{e.failures.length > 0 && <span className="block max-w-[46ch] text-[12px] font-normal text-ink-2">{e.failures[0]}{e.failures.length > 1 && `, and ${e.failures.length - 1} more`}</span>}</th>
                <td className="num py-2">{e.passed} of {e.problems}</td>
                <td className="num py-2">{e.behind === null ? 'none passed' : Math.abs(e.behind) < 5e-5 ? 'the same' : `${percent(e.behind)} ${e.behind > 0 ? 'worse' : 'better'}`}</td>
                <td className="py-2">{e.repeatable ? 'yes' : 'no'}</td>
                <td className="num py-2 text-right">{e.seconds}</td>
              </tr>
            ))}
            {c.simple !== null && <tr className="border-t border-line text-ink-2"><th scope="row" className="py-2 font-normal">The simple way by hand</th><td /><td className="num">{Math.abs(c.simple) < 5e-5 ? 'the same' : `${percent(c.simple)} ${c.simple > 0 ? 'worse' : 'better'}`}</td><td /><td /></tr>}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-3">
        <select value="" disabled={!!busy} aria-label={`Enter a solver in ${c.title}`} onChange={(e) => act('enter', enterChallenge(c.id, e.target.value))} className={input}><option value="" disabled>{busy === 'enter' ? 'Solving the hidden problems' : 'Enter a solver'}</option>{fits.map((s) => <option key={s.name} value={s.name}>{title(s.name)}</option>)}</select>
        <Button size="sm" variant="outline" disabled={!!busy} onClick={() => { setBusy('evolve'); evolveChallenge(c.id).then((r) => navigate('/app/solve/' + r.id), (e) => { setError(message(e)); setBusy(''); }); }}><Sparkles size={13} /> Have the model invent a method</Button>
        <a href={`/api/challenges/${c.id}/public`} download className="flex items-center gap-1.5 text-[13px] font-semibold text-brand underline"><Download size={13} /> The problem, to hand out</a>
        <span className="ml-auto"><Button size="sm" variant="danger" aria-label={`Delete ${c.title}`} disabled={!!busy} onClick={() => window.confirm(`Delete ${c.title} and its results?`) && act('delete', removeChallenge(c.id))}><Trash2 size={12} /></Button></span>
      </div>
      {error && <div className="px-4 pb-4"><Problem text={error} /></div>}
    </li>
  );
}

export function Challenges({ solvers }: { solvers: SolverInfo[] }) {
  const all = useRemote(listChallenges, 0);
  if (all.state !== 'ready' || !all.data.length) return null;
  return (
    <section id="challenges" className="mt-12 scroll-mt-4">
      <h3 className={heading}>Challenges</h3>
      <p className="mt-2 max-w-[75ch] text-[13px] text-ink-2">A new method is worth using when it does well on problems it has not seen. Save what you write or what the model invents, and enter it here. <Link to="/app/solve/write" className="font-semibold underline underline-offset-4">Write a solver</Link></p>
      <ul className="mt-4 space-y-5">{all.data.map((c) => <Board key={c.id} c={c} solvers={solvers} onChange={all.refresh} />)}</ul>
    </section>
  );
}
