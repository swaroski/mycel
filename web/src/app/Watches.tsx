/** Plans kept under watch: other systems send new facts, and a person decides whether a new plan replaces the old. */
import { Check, Eye, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Status, type Tone } from '../components/ui';
import { acceptPlan, createWatch, listWatches, removeWatch, watchHistory, type Watch } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago } from './data';
import { input } from './SolveFields';
import { metricText, title } from './solve';
import { Line } from './WhatIf';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STATES: Record<string, [string, Tone]> = { waiting: ['Waiting for news', 'idle'], holds: ['Still works', 'done'], broken: ['No longer works', 'failed'], changed: ['Something new', 'waiting'], unsolved: ['Could not be judged', 'waiting'] };

const Problem = ({ text }: { text: string }) => (text ? <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p> : null);

/** On a finished solve: starts a watch, and shows once how to send it news. */
export function KeepWatch({ id, name, tables }: { id: string; name: string; tables: string[] }) {
  const [made, setMade] = useState<{ path: string; token: string } | null>(null);
  const [error, setError] = useState('');
  const url = window.location.origin + made?.path;
  const example = `curl -X POST ${url} \\\n  -H 'Authorization: Bearer ${made?.token}' \\\n  -d '{"tables": {"${tables[0] ?? 'table'}": "the new file as text"}}'`;
  return (
    <section>
      <h3 className={heading}>Keep it under watch</h3>
      {!made ? (
        <>
          <p className="mt-2 text-[12.5px] text-ink-2">Other systems can send new facts, such as a sick employee or a late supplier. Mycel then checks whether this plan still works and prepares a new one if it does not. You decide whether to use it.</p>
          <div className="mt-3"><Button size="sm" variant="outline" onClick={() => createWatch(id, name.slice(0, 100)).then(setMade, (e) => setError(message(e)))}><Eye size={13} /> Watch this plan</Button></div>
        </>
      ) : (
        <div role="status" className="mt-2 text-[12.5px]">
          <p><b className="font-semibold">Copy this now. The token is not shown again.</b></p>
          <textarea readOnly rows={6} value={example} aria-label="How to send new facts" onFocus={(e) => e.target.select()} className={input + ' mt-2 block h-auto w-full py-2 font-mono text-[11.5px] break-all'} />
          <p className="mt-2 text-ink-2"><code className="font-mono">tables</code> replaces a file, <code className="font-mono">add</code> puts rows in one, and <code className="font-mono">changes</code> takes what the what-if panel does, such as <code className="font-mono">staff.hourly_cost * 1.1</code>.</p>
          <Link to="/app/automations" className="mt-2 inline-block font-semibold underline underline-offset-4">See all watched plans</Link>
        </div>
      )}
      <Problem text={error} />
    </section>
  );
}

/** Above a solve that an event started: what became of the plan in force. */
export function News({ solve, watch, usable }: { solve: string; watch: { id: string; state: string; detail: string }; usable: boolean }) {
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const now = useRemote(listWatches, 0, solve + done);
  const mine = now.state === 'ready' ? now.data.find((w) => w.id === watch.id) : undefined;
  return (
    <section className={'mb-6 rounded-[10px] border-2 border-ink p-4 ' + (watch.state === 'broken' ? 'bg-ember-wash' : 'bg-lilac-wash')}>
      <h3 className="serif text-[19px]">{{ broken: 'New facts broke the plan in force', holds: 'New facts arrived, and the plan in force still works', changed: 'New facts brought something up' }[watch.state] ?? 'New facts arrived'}</h3>
      <p className="mt-1 max-w-[80ch] text-[13.5px]">{watch.detail}</p>
      {mine && mine.plan === solve && <p className="mt-2 flex items-center gap-1.5 text-[13px] font-semibold"><Check size={14} /> This is the plan in force now.</p>}
      {mine && mine.plan !== solve && usable && mine.latest === solve && (
        <div className="mt-3 flex flex-wrap items-center gap-3"><Button size="sm" onClick={() => acceptPlan(watch.id, solve).then(() => setDone(true), (e) => setError(message(e)))}><Check size={13} /> Put the plan below in force</Button><Link to={'/app/solve/' + mine.plan} className="text-[13px] font-semibold underline underline-offset-4">Look at the old one</Link></div>
      )}
      {mine && mine.latest !== solve && mine.plan !== solve && <p className="mt-2 text-[13px]">Newer facts have arrived since. <Link to={'/app/solve/' + mine.latest} className="font-semibold underline underline-offset-4">See the newest plan</Link></p>}
      <Problem text={error} />
    </section>
  );
}

/** How a watched plan developed: the numbers of the best plan after each piece of news. */
function History({ watch }: { watch: Watch }) {
  const events = useRemote(() => watchHistory(watch.id), 0, watch.id + watch.last_at + watch.state);
  if (events.state !== 'ready') return null;
  const moving = [...new Set(events.data.flatMap((e) => Object.keys(e.metrics)))].filter((m) => new Set(events.data.map((e) => e.metrics[m])).size > 1);
  const when = (at: string) => new Date(at).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  return (
    <div className="w-full pb-2">
      <Line measures={moving} name="News" about="After each piece of news" points={events.data.map((e, i) => ({ label: when(e.at), x: i, values: e.metrics }))} />
      <div className="overflow-x-auto">
        <table className="w-full min-w-[32rem] text-left text-[12.5px]">
          <thead><tr className="text-muted"><th scope="col" className="py-1.5 font-normal">When</th><th scope="col" className="font-normal">What it did</th>{moving.slice(0, 3).map((m) => <th key={m} scope="col" className="pl-4 text-right font-normal">{title(m)}</th>)}</tr></thead>
          <tbody>{events.data.map((e, i) => <tr key={i} className="border-t border-line align-top"><th scope="row" className="py-1.5 pr-4 font-normal whitespace-nowrap"><Link to={'/app/solve/' + e.solve} className="underline underline-offset-4">{when(e.at)}</Link></th><td className="py-1.5">{i > 0 && <b className="font-semibold">{(STATES[e.state] ?? [e.state])[0]}. </b>}{e.detail}</td>{moving.slice(0, 3).map((m) => <td key={m} className="num py-1.5 pl-4 text-right">{metricText(m, e.metrics[m])}</td>)}</tr>)}</tbody>
        </table>
      </div>
      <p className="mt-2 text-[12.5px] text-ink-2"><Link to={'/app/solve/' + watch.latest + '#what-if'} className="font-semibold underline underline-offset-4">Try what if on the facts as they are now</Link>. An agent or an automation can send news as well. Tell it to pass what it finds to watch <code className="font-mono text-[11.5px]">{watch.id}</code>.</p>
    </div>
  );
}

export function Watches() {
  const [open, setOpen] = useState('');
  const watches = useRemote(listWatches, 3000);
  const [error, setError] = useState('');
  if (watches.state !== 'ready') return null;
  const end = (w: Watch) => window.confirm(`Stop watching ${w.name}? The system that sends its news will be turned away.`) && removeWatch(w.id).then(watches.refresh, (e) => setError(message(e)));
  return (
    <section className="mt-10">
      <h3 className={heading}>Watched plans</h3>
      {watches.data.length === 0 && <p className="py-3 text-[13px] text-muted">Open a finished solve and press Watch this plan. When another system sends new facts, Mycel checks whether the plan still works.</p>}
      <ul>
        {watches.data.map((w) => {
          const [word, tone] = STATES[w.state] ?? [w.state, 'idle' as Tone];
          return (
            <li key={w.id} className="flex flex-wrap items-center gap-3 border-b border-line py-3">
              <span className="min-w-0 grow basis-64"><Link to={'/app/solve/' + (w.state === 'holds' || w.state === 'waiting' ? w.plan : w.latest)} className="block font-semibold hover:text-brand">{w.name}</Link><span className="text-[12.5px] text-muted">{title(w.solver)}. {w.last_at ? `Last news ${ago(w.last_at)}.` : 'No news yet.'} {w.detail}</span></span>
              <Status status={word} tone={tone} />
              <Button size="sm" variant="outline" aria-expanded={open === w.id} onClick={() => setOpen(open === w.id ? '' : w.id)}>History</Button>
              <Button variant="danger" size="sm" aria-label={`Stop watching ${w.name}`} onClick={() => end(w)}><Trash2 size={12} /></Button>
              {open === w.id && <History watch={w} />}
            </li>
          );
        })}
      </ul>
      <Problem text={error} />
    </section>
  );
}
