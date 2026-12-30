import { ArrowUp, Check, CircleAlert, Pause, Play, RotateCw, Square } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Button, DemoNote, Empty, ErrorState, Loading, Status } from '../components/ui';
import { cancelObjective, continueObjective, decideApproval, getWorkspace, pauseObjective, steerObjective, type WsEvent } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { demoScenario, useRun } from './data';
import { WORK } from './demo';
import SwarmView from './SwarmGraph';
import { approvalAsk, buildSwarm, describe, ended } from './swarm';

const TABS = ['Overview', 'Activity', 'Agents', 'Artifacts', 'Evidence'] as const;
type Tab = (typeof TABS)[number];
type P = Record<string, unknown>;

const STEER_HINTS = ['Focus on Canadian competitors.', 'Ask another agent to verify the findings.', 'Do not spend more than $2.'];

/** Client-side pre-check of a steering instruction. The server is the authority; this only explains early. */
function checkSteer(text: string, spent: number, budget: number): { ok: boolean; note: string } {
  const money = text.match(/\$\s?(\d+(?:\.\d+)?)/);
  if (money) {
    const cap = parseFloat(money[1]);
    if (cap < spent) return { ok: false, note: `Not applied. $${spent.toFixed(2)} is already spent, so the limit cannot be $${cap.toFixed(2)}.` };
    if (cap > budget) return { ok: false, note: `Not applied. Raising the budget above $${budget.toFixed(2)} needs the owner's approval.` };
    return { ok: true, note: `Budget lowered to $${cap.toFixed(2)}.` };
  }
  if (/\b(delete|drop|deploy|send|email|pay|purchase|write to)\b/i.test(text)) return { ok: false, note: 'Not applied. That needs a permission this objective does not hold. A request was added to your inbox.' };
  return { ok: true, note: 'Passed to the agents. It is inside this objective\'s permissions and budget.' };
}

function Feed({ events, labels, limit }: { events: WsEvent[]; labels: Map<string, string>; limit?: number }) {
  const list = limit ? events.slice(-limit) : events;
  const end = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (!limit) end.current?.scrollIntoView({ block: 'nearest' });
  }, [events.length, limit]);
  if (!list.length) return <p className="py-6 text-[13px] text-muted">Nothing has happened yet.</p>;
  return (
    <ol className="space-y-px">
      {list.map((e) => {
        const d = describe(e, labels);
        const Icon = d.tone === 'fail' ? CircleAlert : d.tone === 'heal' ? RotateCw : d.tone === 'good' ? Check : null;
        return (
          <li key={e.seq} className={'fade-in flex gap-3 rounded-[5px] px-2 py-1.5 ' + (d.tone === 'fail' ? 'bg-ember-wash text-ember' : d.tone === 'heal' ? 'bg-amber-wash text-amber' : d.tone === 'ask' ? 'bg-pop text-pop-ink' : '')}>
            <span className="num w-6 shrink-0 pt-px text-right font-mono text-[10.5px] opacity-60">{e.seq}</span>
            <span className="grow">{d.text}</span>
            {Icon && <Icon size={14} className="mt-0.5 shrink-0" />}
          </li>
        );
      })}
      <li ref={end} />
    </ol>
  );
}

export default function Objective() {
  const { id = '' } = useParams();
  const [tab, setTab] = useState<Tab>('Overview');
  const [paused, setPaused] = useState(false);
  const [stopped, setStopped] = useState(false);
  const run = useRun(id, paused || stopped);
  const sc = demoScenario(id);
  const row = WORK.find((w) => w.id === id);
  const ws = useRemote(() => (run.demo ? Promise.resolve(null) : getWorkspace(id)), run.demo ? 0 : 2500, id);
  const [steer, setSteer] = useState('');
  const [notes, setNotes] = useState<{ text: string; ok: boolean; note: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [decideError, setDecideError] = useState<string | null>(null);

  const events = run.events;
  const swarm = useMemo(() => buildSwarm(events), [events]);
  const labels = useMemo(() => new Map(swarm.nodes.map((n) => [n.id, n.label])), [swarm]);
  const agents = swarm.nodes.filter((n) => ['agent', 'verifier', 'recovery', 'external'].includes(n.kind));
  const spent = agents.reduce((a, n) => a + n.cost, 0);
  const budget = swarm.nodes.find((n) => n.kind === 'objective')?.budget ?? 0;

  if (run.demo && !row) return <div className="p-6"><Empty title="This objective does not exist." action={<Button to="/app/work" variant="quiet">Back to work</Button>} /></div>;
  if (!run.demo && ws.state === 'loading') return <div className="p-6"><Loading label="Opening the objective" /></div>;
  if (!run.demo && ws.state === 'error') return <div className="p-6"><ErrorState error={ws.error} retry={ws.retry} /></div>;

  const live = !run.demo && ws.state === 'ready' ? ws.data : null;
  const objective = live?.objective ?? row?.objective ?? '';
  const done = ended(events) === 'completed';
  const failed = ended(events) === 'failed' || (!ended(events) && live?.status === 'failed');
  const ask = events.filter((e) => e.kind === 'approval.requested').find((r) => !events.some((e) => e.kind === 'approval.decided' && (e.payload as P).approval_id === (r.payload as P).approval_id));
  // On the local server a pause is an event like any other; the latest one says where it stands.
  const held = !done && !failed && events.findLast((e) => e.kind === 'operator.paused' || e.kind === 'operator.resumed')?.kind === 'operator.paused';
  const status = stopped ? 'Terminated' : failed ? 'Failed' : done ? 'Completed' : ask ? 'Awaiting your decision' : paused || held ? 'Paused' : row?.state === 'Scheduled' ? `Scheduled · ${row.due}` : 'In progress';
  const result = live?.result ?? (done && sc ? sc.report.title : null);
  const delivered = events.find((e) => e.kind === 'result.delivered')?.payload as P | undefined;
  const findings = swarm.nodes.flatMap((n) => n.findings.map((f) => ({ by: n.label, text: f })));

  async function decide(approved: boolean) {
    if (!ask) return;
    setDecideError(null);
    if (run.demo) return run.finish?.();
    setBusy(true);
    try {
      await decideApproval((ask.payload as P).approval_id as string, approved);
    } catch (e) {
      setDecideError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const plan: [string, boolean][] = [
    ['Understand the objective and check permissions', events.some((e) => e.kind === 'policy.decision')],
    ['Find the tools and data that can help', events.some((e) => e.kind === 'discovery')],
    ['Assemble specialists and divide the work', agents.length > 0],
    ['Gather evidence', swarm.nodes.some((n) => n.calls.some((c) => c.ok))],
    ['Verify the findings independently', events.some((e) => e.kind === 'agent.task_verified') || findings.some((f) => /verif|review|check/i.test(f.by))],
    ['Deliver the result', done],
  ];

  return (
    <div className="flex h-full flex-col">
      <header className="border-b-[1.5px] border-ink bg-surface px-4 pt-4">
        <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
          <div className="min-w-0 grow basis-[24rem]">
            <h2 className="serif text-[21px] leading-tight text-balance sm:text-[24px]">{objective}</h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-muted">
              <Status status={status} tone={stopped || failed ? 'failed' : done ? 'done' : ask || paused || held ? 'waiting' : 'active'} />
              {agents.length > 0 && <span>{agents.length} agents</span>}
              {budget > 0 && <span className="num">${spent.toFixed(2)} of ${budget.toFixed(2)}</span>}
              {run.demo ? <DemoNote>Demonstration run</DemoNote> : <span>Live from the local server</span>}
            </div>
          </div>
          <div className="flex gap-1.5">
            {run.demo ? (
              <>
                <Button variant="quiet" size="sm" disabled={done || stopped} onClick={() => setPaused((p) => !p)}>
                  {paused ? <Play size={12} /> : <Pause size={12} />} {paused ? 'Resume' : 'Pause'}
                </Button>
                <Button variant="danger" size="sm" disabled={done || stopped} onClick={() => window.confirm('Terminate this swarm? Work in progress is kept, but agents stop.') && setStopped(true)}>
                  <Square size={11} /> Terminate
                </Button>
              </>
            ) : (
              <>
              {failed && live?.can_continue && (
                <Button size="sm" disabled={busy} onClick={() => { setBusy(true); setDecideError(null); continueObjective(id!).then(() => ws.state === 'ready' && ws.refresh(), (e: unknown) => setDecideError(e instanceof Error ? e.message : String(e))).finally(() => setBusy(false)); }}>
                  <RotateCw size={12} /> Continue
                </Button>
              )}
              <Button variant="quiet" size="sm" disabled={done || failed || busy} onClick={() => id && pauseObjective(id, !held).then(() => setDecideError(null), (e: unknown) => setDecideError(e instanceof Error ? e.message : String(e)))}>
                {held ? <Play size={12} /> : <Pause size={12} />} {held ? 'Resume' : 'Pause'}
              </Button>
              <Button variant="danger" size="sm" disabled={done || failed || busy} onClick={() => window.confirm('Stop this objective? Its agents stop at their next step and it ends as failed.') && id && cancelObjective(id).then(() => setDecideError(null), (e: unknown) => setDecideError(e instanceof Error ? e.message : String(e)))}>
                <Square size={11} /> Stop
              </Button>
              </>
            )}
          </div>
        </div>
        <div role="tablist" aria-label="Objective sections" className="mt-3 flex gap-1 overflow-x-auto">
          {TABS.map((t) => (
            <button key={t} role="tab" type="button" aria-selected={t === tab} onClick={() => setTab(t)} className={'-mb-[1.5px] shrink-0 rounded-t-[6px] border-[1.5px] border-b-0 px-3 py-1.5 text-[13px] font-semibold ' + (t === tab ? 'border-ink bg-paper' : 'border-transparent text-muted hover:text-ink')}>
              {t}
              {t === 'Agents' && agents.length > 0 && <span className="num ml-1.5 font-normal text-muted">{agents.length}</span>}
            </button>
          ))}
        </div>
      </header>

      <div className="flex min-h-0 grow flex-col overflow-y-auto">
        {ask && (
          <div role="alert" className="flex shrink-0 flex-wrap items-center gap-3 border-b-[1.5px] border-ink bg-pop px-4 py-2.5 text-pop-ink">
            <p className="grow basis-64 text-[13.5px]">
              <b>Your decision is needed.</b>{' '}
              {approvalAsk(ask.payload as P)
                ? <>An agent wants to {approvalAsk(ask.payload as P)!.what}: <code className="font-mono text-[12.5px] break-all whitespace-pre-line">{approvalAsk(ask.payload as P)!.detail}</code></>
                : <>An agent wants to: {String((ask.payload as P).action)}{run.demo ? ` (${String((ask.payload as P).resource)})` : ''}.</>}
            </p>
            {decideError && <p className="w-full text-[12px]">Could not record the decision: {decideError}</p>}
            <div className="flex gap-2" data-theme="light">
              <Button variant="quiet" size="sm" disabled={busy} onClick={() => decide(false)}>Reject</Button>
              <Button size="sm" disabled={busy} onClick={() => decide(true)}>Approve</Button>
              <Button variant="ghost" size="sm" to="/app/inbox">Open in inbox</Button>
            </div>
          </div>
        )}

        {tab === 'Overview' && (
          <div className="grid grow lg:min-h-0 lg:grid-cols-[1fr_22rem]">
            <div className="flex min-h-[26rem] flex-col border-b border-line lg:min-h-0 lg:border-r-[1.5px] lg:border-b-0 lg:border-ink">
              {events.length === 0 ? (
                <div className="p-6">
                  <Empty title={row?.state === 'Scheduled' ? 'This work has not started yet.' : 'Waiting for the first event.'}>
                    {row?.state === 'Scheduled' ? `It is scheduled for ${row.due}. The swarm appears here when it runs.` : 'Agents appear here as soon as the objective is accepted.'}
                  </Empty>
                </div>
              ) : (
                <SwarmView events={events} live={run.live && !paused && !stopped} className="grow" />
              )}
            </div>
            <aside className="space-y-6 p-4 lg:overflow-y-auto">
              {result && (
                <section className="overflow-hidden rounded-[8px] border-[1.5px] border-ink bg-surface shadow-lift">
                  <h3 className="border-b-[1.5px] border-ink bg-pop px-3 py-1.5 font-mono text-[10.5px] text-pop-ink">Deliverable</h3>
                  <div className="p-3">
                    {sc ? (
                      <>
                        <p className="serif text-[18px] leading-tight">{sc.report.title}</p>
                        <ol className="mt-2 space-y-1.5 text-[12.5px] text-ink-2">{sc.report.items.map((it) => <li key={it}>{it}</li>)}</ol>
                        <Link to="/app/artifacts" className="mt-3 inline-block text-[12.5px] font-semibold text-brand underline">Open in Artifact Studio</Link>
                      </>
                    ) : (
                      <p className="text-[13px] whitespace-pre-wrap">{result}</p>
                    )}
                  </div>
                </section>
              )}
              <section>
                <h3 className="serif text-[16px]">Plan</h3>
                <ol className="mt-2 space-y-1.5">
                  {plan.map(([step, ok], i) => {
                    const current = !ok && (i === 0 || plan[i - 1][1]) && !done && !failed;
                    return (
                      <li key={step} className={'flex items-start gap-2.5 ' + (ok ? '' : current ? 'font-semibold' : 'text-muted')}>
                        <span className={'mt-0.5 grid size-4 shrink-0 place-items-center rounded-full border-[1.5px] ' + (ok ? 'border-ink bg-brand text-brand-ink' : current ? 'border-ink bg-pop' : 'border-line-2')}>
                          {ok && <Check size={10} strokeWidth={3} />}
                        </span>
                        {step}
                      </li>
                    );
                  })}
                </ol>
              </section>
              <section>
                <div className="flex items-baseline justify-between">
                  <h3 className="serif text-[16px]">Latest</h3>
                  <button type="button" className="text-[12px] text-brand underline" onClick={() => setTab('Activity')}>All activity</button>
                </div>
                <div className="mt-1 -mx-2 text-[12.5px]"><Feed events={events} labels={labels} limit={6} /></div>
              </section>
            </aside>
          </div>
        )}

        {tab === 'Activity' && <div className="mx-auto max-w-3xl p-4"><Feed events={events} labels={labels} /></div>}

        {tab === 'Agents' && (
          <div className="p-4">
            {agents.length === 0 ? <Empty title="No agents yet.">Mycel assembles them once the objective starts. You never have to define them yourself.</Empty> : (
              <div className="overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface">
                <table className="w-full min-w-[40rem] text-left">
                  <thead className="border-b-[1.5px] border-ink text-[12px] text-muted">
                    <tr>{['Agent', 'Status', 'Working on', 'Tool calls', 'Cost'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr>
                  </thead>
                  <tbody>
                    {agents.map((n) => (
                      <tr key={n.id} className="border-b border-line last:border-0">
                        <td className="px-3 py-2.5 font-semibold">{n.label}<span className="block font-mono text-[10.5px] font-normal text-muted">{n.kind}{n.org ? ` · ${n.org}` : ''}</span></td>
                        <td className="px-3 py-2.5"><Status status={n.status} /></td>
                        <td className="px-3 py-2.5 text-ink-2">{n.tasks.at(-1) ?? '—'}</td>
                        <td className="num px-3 py-2.5">{n.calls.length}{n.calls.some((c) => !c.ok) && <span className="ml-1 text-ember">({n.calls.filter((c) => !c.ok).length} failed)</span>}</td>
                        <td className="num px-3 py-2.5">{n.cost ? `$${n.cost.toFixed(2)}` : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {tab === 'Artifacts' && (
          <div className="p-4">
            {!result ? <Empty title="No deliverables yet.">Reports, spreadsheets, code and other results appear here as agents produce them.</Empty> : (
              <div className="max-w-2xl rounded-[8px] border-[1.5px] border-ink bg-surface p-4 shadow-lift">
                <p className="font-mono text-[10.5px] text-muted">{sc ? 'Report' : 'Result'}</p>
                <p className="serif mt-1 text-[20px] leading-tight">{sc?.report.title ?? 'Objective result'}</p>
                {sc ? <ol className="mt-3 list-decimal space-y-1.5 pl-5 text-ink-2">{sc.report.items.map((it) => <li key={it}>{it}</li>)}</ol> : <p className="mt-3 whitespace-pre-wrap text-ink-2">{result}</p>}
                {sc && <Button to="/app/artifacts" variant="quiet" size="sm" className="mt-4">Open in Artifact Studio</Button>}
              </div>
            )}
          </div>
        )}

        {tab === 'Evidence' && (
          <div className="mx-auto max-w-3xl space-y-6 p-4">
            {findings.length === 0 && !delivered && <Empty title="No evidence yet.">Findings are listed here with the agent that produced them, so every claim in the result can be traced.</Empty>}
            {findings.length > 0 && (
              <section>
                <h3 className="serif text-[17px]">Findings</h3>
                <ul className="mt-2 divide-y divide-line rounded-[8px] border-[1.5px] border-ink bg-surface">
                  {findings.map((f, i) => (
                    <li key={i} className="grid gap-x-4 px-3 py-2.5 sm:grid-cols-[11rem_1fr]"><span className="text-[12.5px] font-semibold">{f.by}</span><span className="text-ink-2">{f.text}</span></li>
                  ))}
                </ul>
              </section>
            )}
            {delivered?.evidence ? (
              <section>
                <h3 className="serif text-[17px]">Tool output</h3>
                <pre className="mt-2 overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface p-3 font-mono text-[12px] whitespace-pre-wrap">{String((delivered.evidence as P).tool_output ?? '')}</pre>
                <p className="mt-2 text-[12.5px] text-muted">{String((delivered.evidence as P).audit_events ?? 0)} authorization decisions are recorded in the audit trail. <Link className="text-brand underline" to="/app/security">View the audit trail</Link></p>
              </section>
            ) : null}
          </div>
        )}
      </div>

      <footer className="border-t-[1.5px] border-ink bg-surface p-3">
        {notes.slice(-2).map((n, i) => (
          <p key={i} className={'mb-2 rounded-[6px] px-2.5 py-1.5 text-[12.5px] ' + (n.ok ? 'bg-lilac-wash' : 'bg-ember-wash text-ember')}><b>"{n.text}"</b> {n.note}</p>
        ))}
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              const text = steer.trim();
              if (!text) return;
              if (run.demo) setNotes((n) => [...n, { text, ...checkSteer(text, spent, budget || row?.budget || 0) }]);
              else if (id) steerObjective(id, text).then(() => setDecideError(null), (err: unknown) => setDecideError(err instanceof Error ? err.message : String(err)));
              setSteer('');
            }}
          >
            <label className="grow">
              <span className="sr-only">Steer this work</span>
              <input value={steer} onChange={(e) => setSteer(e.target.value)} maxLength={500} disabled={done || stopped || (!run.demo && failed)} placeholder={done ? 'This objective is finished.' : 'Steer this work, for example: ' + STEER_HINTS[notes.length % 3]} className="h-10 w-full rounded-[6px] border-[1.5px] border-ink bg-paper px-3 outline-none placeholder:text-muted focus:bg-surface disabled:opacity-50" />
            </label>
            <Button type="submit" disabled={!steer.trim() || done || stopped || (!run.demo && failed)} aria-label="Send instruction" className="h-10 w-10 !px-0"><ArrowUp size={16} /></Button>
          </form>

        {!run.demo && <p className="mt-1.5 text-[11.5px] text-muted">Agents see an instruction at their next step. It gives them no new permissions: every call is still checked.</p>}
        {run.demo && <p className="mt-1.5 text-[11.5px] text-muted">Instructions are checked against this objective's permissions and budget. In the demonstration the check runs in your browser; on a server it is enforced by the policy engine.</p>}
      </footer>
    </div>
  );
}
