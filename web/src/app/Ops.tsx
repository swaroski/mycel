/** Operations screens: the dashboard, the fleet, external agents and self-healing. */
import { ArrowRight, Pause, Play, Square } from 'lucide-react';
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Button, DemoNote, Empty, ErrorState, Status } from '../components/ui';
import { addPartner, agentFileUrl, getFederation, getSystem, listAgentFiles, listAgents, listIntegrations, removePartner, retireAgent, listEpisodes, listPendingApprovals, listSkills, setFleetLimits, type Integration, type SystemStatus } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { agentsOf, ago, incidentsOf, useOrg, useRuns, useWork, type AgentRow, type AgentState, type RunView } from './data';
import { EXTERNAL, GRANTS, IMPROVEMENTS, INTEGRATIONS, KNOWLEDGE, OPS, REQUESTS, WORK, type Trust } from './demo';
import { axis, input, panel, perDay, tip } from './More';
import { OutsideAis } from './Keys';
import { Page, Remote, Seg } from './Pages';
import { describe } from './swarm';

const th = 'border-b-[1.5px] border-ink px-3 py-2 text-left text-[12px] font-medium text-muted';
const td = 'border-b border-line px-3 py-2.5 align-top';
const objectiveLink = (run: RunView) => (
  <Link to={'/app/objective/' + run.id} className="block max-w-[22rem] truncate text-ink-2 hover:text-ink hover:underline">{run.objective}</Link>
);

function Tile({ label, value, note, to, hot }: { label: string; value: string; note: string; to: string; hot?: boolean }) {
  return (
    <Link to={to} className={'group block rounded-[8px] border-[1.5px] border-ink p-3.5 transition-[transform,box-shadow] duration-200 ease-out-expo hover:-translate-y-0.5 hover:shadow-[3px_3px_0_var(--ink)] ' + (hot ? 'bg-pop text-pop-ink' : 'bg-surface')}>
      <span className="flex items-center justify-between text-[12.5px] opacity-75">{label}<ArrowRight size={13} className="opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" /></span>
      <span className="num mt-1 block font-display text-[34px] leading-none font-bold">{value}</span>
      <span className="mt-1.5 block text-[12.5px] opacity-80">{note}</span>
    </Link>
  );
}

function Box({ title, to, more = 'Manage', children, className = '' }: { title: string; to?: string; more?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={panel + ' flex min-w-0 flex-col ' + className}>
      <header className="flex items-baseline justify-between gap-3 border-b-[1.5px] border-ink px-3.5 py-2.5">
        <h2 className="serif text-[17px]">{title}</h2>
        {to && <Link to={to} className="shrink-0 text-[12.5px] font-medium text-brand underline">{more}</Link>}
      </header>
      {children}
    </section>
  );
}

function Fact({ label, value, to, tone }: { label: string; value: React.ReactNode; to?: string; tone?: 'active' | 'done' | 'waiting' | 'failed' | 'idle' }) {
  const body = (
    <>
      <span className="text-ink-2">{label}</span>
      <span className="ml-auto text-right font-medium">{tone ? <Status status={String(value)} tone={tone} /> : value}</span>
    </>
  );
  const cls = 'flex items-center gap-3 border-b border-line px-3.5 py-2.5 last:border-0';
  return to ? <Link to={to} className={cls + ' hover:bg-lilac-wash'}>{body}</Link> : <div className={cls}>{body}</div>;
}

const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;

/* ───────────────────────── Dashboard ───────────────────────── */

export function Dashboard() {
  const { org } = useOrg();
  const demo = org === 'demo';
  const runs = useRuns();
  const work = useWork();
  const over = useRemote(
    async () => (demo ? null : { system: await getSystem(), approvals: (await listPendingApprovals()).length, skills: await listSkills(), episodes: (await listEpisodes()).length, services: (await listIntegrations()).length }),
    demo ? 0 : 5000,
    org,
  );
  if (runs.state !== 'ready') return <Page wide><Remote r={runs} label="Loading the fleet">{() => null}</Remote></Page>;
  if (work.state !== 'ready') return <Page wide><Remote r={work} label="Loading work">{() => null}</Remote></Page>;
  if (over.state !== 'ready') return <Page wide><Remote r={over} label="Loading system status">{() => null}</Remote></Page>;

  const live = over.data;
  const rows = work.data.filter((w) => !w.id.startsWith('auto:'));
  const agents = agentsOf(runs.data);
  const busy = agents.filter((a) => a.state === 'Running' || a.state === 'Recovering').length;
  const activeSwarms = rows.filter((w) => w.state === 'In progress' || w.state === 'Awaiting input');
  const done = rows.filter((w) => w.state === 'Completed').length;
  const failed = rows.filter((w) => w.state === 'Failed').length;
  const incidents = incidentsOf(runs.data);
  const broke = incidents.filter((i) => !i.prevented);
  const recovered = broke.filter((i) => i.via).length;
  const avoided = incidents.length - broke.length;
  const decisions = live ? live.approvals : REQUESTS.length;
  const demoSkills = KNOWLEDGE.filter((k) => k.section === 'Learned skills' || k.section === 'Recovery procedures').flatMap((k) => k.items);
  const demoMemory = KNOWLEDGE.filter((k) => k.section === 'Experiences' || k.section === 'Memory').flatMap((k) => k.items);
  const skillsOn = live ? live.skills.filter((s) => s.active).length : demoSkills.length;
  const candidates = IMPROVEMENTS.filter((i) => i.state === 'candidate').length;
  const daily = live
    ? perDay(rows.filter((w) => w.created).map((w) => ({ status: w.state === 'Completed' ? 'completed' : w.state === 'Failed' ? 'failed' : 'running', created_at: w.created! })))
    : OPS.daily.map((d) => ({ day: d.day, completed: d.completed, failed: d.failed, running: 0 }));
  const recent = runs.data
    .flatMap((run) => run.events.slice(-3).map((e) => ({ run, e, at: (e as { created_at?: string }).created_at ?? '' })))
    .sort((a, b) => b.at.localeCompare(a.at))
    .slice(0, 8);

  return (
    <Page wide>
      <Link to="/app/inbox" className={'flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[8px] border-[1.5px] border-ink px-3.5 py-2.5 ' + (decisions ? 'bg-pop text-pop-ink' : 'bg-surface')}>
        <span className="font-semibold">{decisions ? `${plural(decisions, 'decision')} waiting for you.` : 'Nothing needs you right now.'}</span>
        <span className="opacity-80">{decisions ? 'Agents have paused where they need your say.' : 'Agents will stop and ask here when they reach something sensitive.'}</span>
        <span className="ml-auto flex items-center gap-1 font-semibold">Open inbox <ArrowRight size={14} /></span>
      </Link>

      <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Tile label="Agents working" value={String(busy)} note={`${agents.length} in ${plural(runs.data.length, 'swarm')}`} to="/app/fleet" />
        <Tile label="Active swarms" value={String(activeSwarms.length)} note={`${activeSwarms.filter((w) => w.state === 'Awaiting input').length} waiting for a decision`} to="/app/swarms" />
        <Tile label="Decisions waiting" value={String(decisions)} note={decisions ? 'Oldest first in the inbox' : 'Inbox is clear'} to="/app/inbox" hot={decisions > 0} />
        <Tile label="Objectives completed" value={done + failed ? `${Math.round((done / (done + failed)) * 100)}%` : 'n/a'} note={`${done} completed, ${failed} failed`} to="/app/work" />
        <Tile label="Failures recovered" value={broke.length ? `${recovered} of ${broke.length}` : '0'} note={avoided ? `${avoided} more avoided by a learned skill` : 'Without a person stepping in'} to="/app/healing" />
        <Tile label="Skills in use" value={String(skillsOn)} note={live ? `${plural(live.skills.length, 'skill')} learned in total` : `${plural(candidates, 'candidate')} awaiting review`} to="/app/skills" />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_22rem]">
        <Box title="Swarms" to="/app/swarms" more="All swarms">
          {runs.data.length === 0 ? (
            <div className="p-4"><Empty title="No swarms yet" action={<Button to="/app">Start an objective</Button>}>A swarm forms when you hand Mycel an objective.</Empty></div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[34rem] text-left">
                <thead><tr><th className={th}>Objective</th><th className={th}>Status</th><th className={th}>Agents</th><th className={th}>{demo ? 'Spent' : 'Started'}</th><th className={th}>Recoveries</th></tr></thead>
                <tbody>
                  {runs.data.slice(0, 6).map((run) => {
                    const w = WORK.find((x) => x.id === run.id);
                    return (
                      <tr key={run.id}>
                        <td className={td}>{objectiveLink(run)}</td>
                        <td className={td}><Status status={run.state} tone={run.state === 'In progress' ? 'active' : run.state === 'Completed' ? 'done' : run.state === 'Failed' ? 'failed' : 'waiting'} /></td>
                        <td className={td + ' num'}>{agentsOf([run]).length}</td>
                        <td className={td + ' num whitespace-nowrap text-ink-2'}>{w ? `$${w.spent.toFixed(2)} of $${w.budget.toFixed(2)}` : run.when ? ago(run.when) : ''}</td>
                        <td className={td + ' num'}>{incidentsOf([run]).filter((i) => i.via && !i.prevented).length}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Box>

        <Box title="System" to="/app/security" more="Security">
          {live ? (
            <SystemFacts s={live.system} />
          ) : (
            <div>
              <Fact label="Agent runtime" value="Healthy" tone="active" />
              <Fact label="Connections" value={`${INTEGRATIONS.filter((i) => i.status === 'Connected').length} connected, ${INTEGRATIONS.filter((i) => i.status === 'Degraded').length} degraded`} to="/app/connections" />
              <Fact label="Audit chain" value="Verified" tone="done" to="/app/security" />
              <Fact label="External agents" value={`${EXTERNAL.filter((e) => e.trust !== 'Blocked').length} admitted, ${EXTERNAL.filter((e) => e.trust === 'Blocked').length} blocked`} to="/app/external" />
              <Fact label="Agents per swarm" value="12 at most, 3 levels deep" to="/app/fleet" />
            </div>
          )}
        </Box>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2 xl:grid-cols-[1fr_1fr_22rem]">
        <Box title="Objectives per day" to="/app/usage" more="Usage">
          {daily.length === 0 ? <p className="p-4 text-ink-2">Nothing has run yet.</p> : (
            <div className="h-56 p-2" role="img" aria-label={`Bar chart of objectives per day. ${daily.reduce((n, d) => n + d.completed, 0)} completed and ${daily.reduce((n, d) => n + d.failed, 0)} failed over ${plural(daily.length, 'day')}.`}>
              <ResponsiveContainer>
                <BarChart data={daily} margin={{ left: -20, top: 6 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" allowDecimals={false} /><Tooltip {...tip} /><Bar dataKey="completed" stackId="a" fill="var(--brand)" stroke="var(--ink)" isAnimationActive={false} /><Bar dataKey="failed" stackId="a" fill="var(--ember)" stroke="var(--ink)" isAnimationActive={false} /><Bar dataKey="running" stackId="a" fill="var(--pop)" stroke="var(--ink)" isAnimationActive={false} /></BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Box>

        <Box title="What the workspace has learned">
          <Fact label="Self-healing" value={broke.length || avoided ? `${recovered} recovered, ${avoided} avoided` : 'No failures yet'} to="/app/healing" />
          <Fact label="Skills" value={live ? `${skillsOn} in memory of ${live.skills.length} learned` : `${demoSkills.length} validated`} to="/app/skills" />
          <Fact label="Memory" value={live ? plural(live.episodes, 'experience') : plural(demoMemory.length, 'entry', 'entries')} to="/app/memory" />
          <Fact label="Learning" value={live ? plural(live.skills.filter((s) => s.promoted_at).length, 'promotion') : `${plural(candidates, 'candidate')}, ${IMPROVEMENTS.filter((i) => i.state === 'accepted').length} accepted`} to="/app/learning" />
          <Fact label="External agents" value={live ? (live.services ? plural(live.services, 'service') + ' connected' : 'None connected') : plural(EXTERNAL.filter((e) => e.trust !== 'Blocked').length, 'agent') + ' admitted'} to="/app/external" />
        </Box>

        <Box title="Latest activity" to="/app/activity" more="All activity" className="lg:col-span-2 xl:col-span-1">
          {recent.length === 0 ? <p className="p-4 text-ink-2">Nothing has happened yet.</p> : (
            <ul>
              {recent.map(({ run, e }) => {
                const d = describe(e, new Map(run.swarm.nodes.map((n) => [n.id, n.label])));
                return (
                  <li key={run.id + e.seq} className="border-b border-line px-3.5 py-2 last:border-0">
                    <Link to={'/app/objective/' + run.id} className="block hover:underline">
                      <span className={'line-clamp-2 ' + (d.tone === 'fail' ? 'text-ember' : '')}>{d.text}</span>
                      <span className="block truncate text-[12px] text-muted">{run.objective}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </Box>
      </div>
    </Page>
  );
}

function SystemFacts({ s }: { s: SystemStatus }) {
  return (
    <div>
      <Fact label="Mycel server" value="Connected" tone="active" />
      <Fact label="Model provider" value={<span className="block max-w-[11rem] truncate" title={s.model_provider}>{s.model_provider}</span>} to="/app/connections" />
      <Fact label="Capabilities registered" value={s.capabilities} to="/app/connections" />
      <Fact label="Audit chain" value={s.audit.chain_valid ? `Verified, ${plural(s.audit.events, 'event')}` : 'Broken'} tone={s.audit.chain_valid ? 'done' : 'failed'} to="/app/security" />
      <Fact label="Agent slots in use" value={`${s.ledger.active_agents} of ${s.ledger.budget.max_concurrent_agents}`} to="/app/fleet" />
    </div>
  );
}

/* ───────────────────────── Fleet ───────────────────────── */

const F_TABS = ['Agents', 'Standing', 'Tasks', 'Messages', 'Limits'] as const;
const KIND: Record<string, string> = { agent: 'Agent', verifier: 'Verifier', recovery: 'Recovery', external: 'External' };
const agentTone = (s: string) => (s === 'Running' ? 'active' : s === 'Finished' ? 'done' : s === 'Failed' || s === 'Terminated' ? 'failed' : 'waiting') as 'active' | 'done' | 'failed' | 'waiting';

export function Fleet() {
  const { org } = useOrg();
  const demo = org === 'demo';
  const runs = useRuns();
  const [tab, setTab] = useState<(typeof F_TABS)[number]>('Agents');
  const [q, setQ] = useState('');
  const [show, setShow] = useState<'All' | AgentState>('All');
  // Demonstration only: what you did to an agent in this session.
  const [acted, setActed] = useState<Record<string, 'Paused' | 'Terminated'>>({});

  return (
    <Page wide>
      <div className="flex flex-wrap items-center gap-3">
        <Seg value={tab} onChange={setTab} options={F_TABS} label="Fleet view" />
        {(tab === 'Agents' || tab === 'Messages') && (
          <label className="grow basis-48"><span className="sr-only">Search</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tab === 'Agents' ? 'Search agents, tasks and swarms' : 'Search messages'} className={input + ' w-full'} /></label>
        )}
      </div>
      <div className="mt-4">
        <Remote r={runs} label="Loading the fleet">
          {(list) => {
            if (tab === 'Limits') return demo ? <DemoLimits /> : <Limits />;
            if (tab === 'Standing') return demo ? <Empty title="Sample data has no standing agents">Switch to the local workspace to see the agents its server keeps between objectives.</Empty> : <Standing />;
            if (list.length === 0) return <Empty title="No agents yet" action={<Button to="/app">Start an objective</Button>}>Agents appear here as soon as a swarm forms around an objective.</Empty>;
            if (tab === 'Tasks') return <Tasks runs={list} />;
            if (tab === 'Messages') return <Messages runs={list} q={q} demo={demo} />;
            const all = agentsOf(list);
            const stateOf = (a: AgentRow): AgentState | 'Paused' | 'Terminated' => (a.key in acted ? acted[a.key] : a.state);
            const needle = q.trim().toLowerCase();
            const rows = all.filter((a) => (show === 'All' || a.state === show) && (!needle || (a.node.label + a.run.objective + a.node.tasks.join(' ')).toLowerCase().includes(needle)));
            const count = (s: AgentState) => all.filter((a) => a.state === s).length;
            const states = (['Running', 'Recovering', 'Sleeping', 'Finished', 'Failed'] as const).filter((s) => count(s) > 0);
            return (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <Seg value={show} onChange={setShow} options={['All', ...states].map((s) => [s, <>{s} <span className="num opacity-70">{s === 'All' ? all.length : count(s as AgentState)}</span></>] as ['All' | AgentState, React.ReactNode])} label="Agent state" />
                  {demo && <DemoNote>Controls here change the sample only</DemoNote>}
                </div>
                <div className={panel + ' mt-3 overflow-x-auto'}>
                  <table className="w-full min-w-[52rem] text-left">
                    <thead><tr><th className={th}>Agent</th><th className={th}>Swarm</th><th className={th}>Status</th><th className={th}>Working on</th><th className={th}>Tool calls</th>{demo && <><th className={th}>Spent</th><th className={th}><span className="sr-only">Controls</span></th></>}</tr></thead>
                    <tbody>
                      {rows.map((a) => {
                        const s = stateOf(a);
                        const open = s === 'Running' || s === 'Recovering' || s === 'Sleeping' || s === 'Paused';
                        return (
                          <tr key={a.key} className={s === 'Terminated' ? 'opacity-55' : ''}>
                            <td className={td}>
                              <span className="font-semibold">{a.node.label}</span>
                              <span className="block text-[12px] text-muted">{KIND[a.node.kind]}{a.node.org ? ` from ${a.node.org}` : ''}</span>
                            </td>
                            <td className={td}>{objectiveLink(a.run)}</td>
                            <td className={td}><Status status={s} tone={agentTone(s)} /></td>
                            <td className={td + ' max-w-[18rem] text-ink-2'}><span className="line-clamp-2 first-letter:uppercase">{a.node.tasks.at(-1) ?? a.node.findings.at(-1) ?? 'Waiting for a task'}</span></td>
                            <td className={td + ' num'}>{a.node.calls.length}</td>
                            {demo && (
                              <>
                                <td className={td + ' num whitespace-nowrap'}>${a.node.cost.toFixed(2)}{a.node.budget ? <span className="text-muted"> of ${a.node.budget.toFixed(2)}</span> : null}</td>
                                <td className={td + ' text-right whitespace-nowrap'}>
                                  {open && (
                                    <span className="inline-flex gap-1.5">
                                      <Button size="sm" variant="quiet" aria-label={`${s === 'Paused' ? 'Resume' : 'Pause'} ${a.node.label}`} onClick={() => setActed(({ [a.key]: was, ...rest }) => (was === 'Paused' ? rest : { ...rest, [a.key]: 'Paused' }))}>
                                        {s === 'Paused' ? <><Play size={12} /> Resume</> : <><Pause size={12} /> Pause</>}
                                      </Button>
                                      <Button size="sm" variant="danger" aria-label={`Terminate ${a.node.label}`} onClick={() => window.confirm(`Terminate ${a.node.label}? Its unfinished task goes back to the swarm.`) && setActed((o) => ({ ...o, [a.key]: 'Terminated' }))}>
                                        <Square size={11} /> Terminate
                                      </Button>
                                    </span>
                                  )}
                                </td>
                              </>
                            )}
                          </tr>
                        );
                      })}
                      {rows.length === 0 && <tr><td className={td + ' text-ink-2'} colSpan={7}>No agent matches.</td></tr>}
                    </tbody>
                  </table>
                </div>
                {!demo && <p className="mt-3 max-w-[70ch] text-[12.5px] text-muted">This server cannot pause a single agent. You can retire one for good on the Standing tab and set limits on the Limits tab. To end an objective, press Stop on its page.</p>}
              </>
            );
          }}
        </Remote>
      </div>
    </Page>
  );
}

function Tasks({ runs }: { runs: RunView[] }) {
  const cards = agentsOf(runs).flatMap((a) =>
    a.node.tasks.map((text, i) => {
      const last = i === a.node.tasks.length - 1;
      const col = a.state === 'Failed' && last ? 'Failed' : a.state === 'Finished' || !last ? 'Done' : a.run.state === 'Awaiting input' ? 'Waiting for you' : 'In progress';
      return { key: `${a.key}/${i}`, text, a, col };
    }),
  );
  const cols = ['In progress', 'Waiting for you', 'Done', 'Failed'].filter((c) => c !== 'Failed' || cards.some((k) => k.col === 'Failed'));
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-[repeat(auto-fit,minmax(0,1fr))]">
      {cols.map((c) => {
        const mine = cards.filter((k) => k.col === c);
        return (
          <section key={c} aria-label={c} className="min-w-0 rounded-[8px] border-[1.5px] border-ink bg-sunk">
            <h2 className="flex items-baseline justify-between border-b-[1.5px] border-ink px-3 py-2 font-semibold">{c}<span className="num text-[12px] text-muted">{mine.length}</span></h2>
            <ul className="max-h-[32rem] space-y-2 overflow-y-auto p-2">
              {mine.length === 0 && <li className="px-1 py-3 text-[12.5px] text-muted">Nothing here.</li>}
              {mine.map((k) => (
                <li key={k.key} className="rounded-[6px] border border-ink bg-surface p-2.5">
                  <p className="line-clamp-3 first-letter:uppercase">{k.text}</p>
                  <p className="mt-1.5 truncate text-[12px] text-muted">{k.a.node.label} · <Link className="hover:underline" to={'/app/objective/' + k.a.run.id}>{k.a.run.objective}</Link></p>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Messages({ runs, q, demo }: { runs: RunView[]; q: string; demo: boolean }) {
  const needle = q.trim().toLowerCase();
  const rows = runs.flatMap((run) => {
    const name = new Map(run.swarm.nodes.map((n) => [n.id, n.label]));
    return run.swarm.messages.map((m) => ({ key: `${run.id}/${m.seq}`, run, from: name.get(m.from) ?? m.from, to: name.get(m.to) ?? m.to, text: m.text }));
  }).filter((m) => !needle || (m.from + m.to + m.text + m.run.objective).toLowerCase().includes(needle));
  if (rows.length === 0)
    return (
      <Empty title={needle ? 'No message matches.' : 'No messages between agents yet.'}>
        {demo || needle ? 'Agents message each other directly while they work. Those messages are listed here.' : 'On this server the two agents coordinate through the task board. Mailbox messages from the messaging crate are not emitted as events yet.'}
      </Empty>
    );
  return (
    <ul className={panel}>
      {rows.map((m) => (
        <li key={m.key} className="grid gap-x-4 gap-y-0.5 border-b border-line px-3.5 py-2.5 last:border-0 md:grid-cols-[15rem_1fr]">
          <span className="font-semibold">{m.from} <span className="font-normal text-muted">to</span> {m.to}</span>
          <span className="min-w-0">
            <span className="block">{m.text}</span>
            <Link to={'/app/objective/' + m.run.id} className="block truncate text-[12px] text-muted hover:underline">{m.run.objective}</Link>
          </span>
        </li>
      ))}
    </ul>
  );
}

function LimitForm({ agents, depth, onSave, busy, note }: { agents: number; depth: number; onSave: (agents: number, depth: number) => void; busy?: boolean; note: string }) {
  const [a, setA] = useState(agents);
  const [d, setD] = useState(depth);
  const valid = Number.isInteger(a) && a >= 1 && a <= 64 && Number.isInteger(d) && d >= 0 && d <= 8;
  return (
    <form className={panel + ' p-4'} onSubmit={(e) => { e.preventDefault(); if (valid) onSave(a, d); }}>
      <h2 className="serif text-[17px]">Fleet limits</h2>
      <p className="mt-1 max-w-[62ch] text-ink-2">{note}</p>
      <div className="mt-4 flex flex-wrap items-end gap-4">
        <label className="block"><span className="mb-1 block text-[12.5px] text-muted">Agents running at once (1 to 64)</span><input type="number" min={1} max={64} step={1} required value={a} onChange={(e) => setA(e.target.valueAsNumber)} className={input + ' num w-32'} /></label>
        <label className="block"><span className="mb-1 block text-[12.5px] text-muted">Levels of delegation (0 to 8)</span><input type="number" min={0} max={8} step={1} required value={d} onChange={(e) => setD(e.target.valueAsNumber)} className={input + ' num w-32'} /></label>
        <Button type="submit" disabled={!valid || busy || (a === agents && d === depth)}>Save limits</Button>
      </div>
      {!valid && <p role="alert" className="mt-2 text-[12.5px] text-ember">Enter whole numbers inside the ranges shown.</p>}
    </form>
  );
}

/** Local workspace: the limits live in the server's spawn ledger, and the server enforces them. */
function Limits() {
  const sys = useRemote(getSystem, 4000);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <Remote r={sys} label="Loading limits">
      {(s, refresh) => (
        <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
          <div>
            <LimitForm
              key={`${s.ledger.budget.max_concurrent_agents}/${s.ledger.budget.max_depth}`}
              agents={s.ledger.budget.max_concurrent_agents}
              depth={s.ledger.budget.max_depth}
              busy={busy}
              note="The server checks these before it creates any agent, and every change is written to the audit log. An objective needs a coordinator and at least one worker, so a limit of 1 stops new work."
              onSave={(max_concurrent_agents, max_depth) => {
                setBusy(true);
                setFleetLimits({ max_concurrent_agents, max_depth }).then(() => { setError(null); refresh(); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e))).finally(() => setBusy(false));
              }}
            />
            {error && <div className="mt-3"><ErrorState error={error} /></div>}
          </div>
          <Box title="In use now">
            <Fact label="Agents running" value={`${s.ledger.active_agents} of ${s.ledger.budget.max_concurrent_agents}`} />
            <Fact label="Spawns so far" value={s.ledger.spent_cost} />
            <Fact label="Spawn budget" value={s.ledger.budget.max_total_cost.toLocaleString()} />
          </Box>
        </div>
      )}
    </Remote>
  );
}

/** Local workspace: the agents the server keeps between objectives, and what each one owns. */
const size = (bytes: number) => (bytes < 1024 ? `${bytes} B` : bytes < 1 << 20 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / (1 << 20)).toFixed(1)} MB`);

/** What one agent's directory holds, each file a download. */
function AgentFiles({ name }: { name: string }) {
  const files = useRemote(() => listAgentFiles(name), 5000, name);
  return (
    <Remote r={files} label={`Loading ${name}'s files`}>
      {(list) => list.length === 0 ? <p className="text-[12.5px] text-muted">{name} has no files yet.</p> : (
        <ul className="grid gap-x-8 sm:grid-cols-2">
          {list.map((f) => (
            <li key={f.path} className="flex items-baseline justify-between gap-3 border-b border-line py-1.5 text-[12.5px]">
              <a href={agentFileUrl(name, f.path)} download={f.path.split('/').pop()} className="min-w-0 truncate font-mono underline decoration-line underline-offset-4 hover:decoration-ink">{f.path}</a>
              <span className="num shrink-0 text-muted">{size(f.bytes)} · {ago(new Date(f.modified * 1000).toISOString())}</span>
            </li>
          ))}
        </ul>
      )}
    </Remote>
  );
}

function Standing() {
  const agents = useRemote(listAgents, 4000);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Remote r={agents} label="Loading standing agents">
      {(list, refresh) =>
        list.length === 0 ? (
          <Empty title="No standing agents yet" action={<Button to="/app">Start an objective</Button>}>The server creates agents for the first objective and keeps them for the next one.</Empty>
        ) : (
          <>
            <div className="overflow-x-auto rounded-[8px] border-[1.5px] border-ink bg-surface">
              <table className="w-full min-w-[52rem] text-left">
                <thead><tr>{['Agent', 'Role', 'State', 'Objectives', 'Last active', 'Its own resources'].map((h) => <th key={h} className={th}>{h}</th>)}<th className={th}><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {list.map((a) => (
                    <tr key={a.id}>
                      <td className={td}><span className="font-medium">{a.name}</span>{a.email && <span className="block text-[12px]">{a.email}</span>}{a.machine && <span className="block text-[12px]">Terminal on {a.machine.replace(/^https?:\/\//, '')}</span>}<span className="block font-mono text-[11px] whitespace-nowrap text-muted">{a.id}</span></td>
                      <td className={td + ' capitalize'}>{a.role}</td>
                      <td className={td}><Status status={a.status === 'Terminated' ? 'Retired' : a.status} tone={a.status === 'Running' ? 'active' : a.status === 'Terminated' ? 'failed' : 'waiting'} /></td>
                      <td className={td + ' num'}>{a.runs}</td>
                      <td className={td + ' whitespace-nowrap text-muted'}>{a.last_active_at ? ago(a.last_active_at) : 'Never'}</td>
                      <td className={td}><span className="flex flex-wrap gap-1.5">{a.resources.map((r) => <span key={r} className="rounded-[4px] border border-ink bg-surface px-1.5 py-0.5 font-mono text-[11px]">{r}</span>)}</span></td>
                      <td className={td + ' text-right whitespace-nowrap'}>
                        {a.role !== 'coordinator' && <Button variant="quiet" size="sm" aria-expanded={open === a.name} aria-label={`${open === a.name ? 'Hide' : 'Show'} ${a.name}'s files`} onClick={() => setOpen(open === a.name ? null : a.name)}>Files</Button>}{' '}
                        {a.status !== 'Terminated' && (
                          <Button variant="danger" size="sm" aria-label={`Retire ${a.name}`} onClick={() => window.confirm(`Retire ${a.name}? It is cut off at once, an objective it is working on fails, and it is never used again.`) && retireAgent(a.name).then(() => { setError(null); refresh(); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e)))}>Retire</Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {open && <section className="mt-3 rounded-[8px] border-[1.5px] border-ink bg-surface p-3" aria-label={`${open}'s files`}><h3 className="serif mb-1.5 text-[16px]">{open}'s files</h3><AgentFiles name={open} /></section>}
            {error && <div className="mt-3"><ErrorState error={error} /></div>}
            <p className="mt-3 max-w-[70ch] text-[12.5px] text-muted">An agent keeps its name, its identity, its own terminal directory and its browser profile from one objective to the next, and sleeps in between. Its grant for each objective is new and covers only the resources listed here.</p>
          </>
        )
      }
    </Remote>
  );
}

function DemoLimits() {
  const [lim, setLim] = useState({ agents: 12, depth: 3 });
  const [budget, setBudget] = useState<Record<string, number>>({});
  const live = WORK.filter((w) => w.state === 'In progress' || w.state === 'Awaiting input');
  return (
    <div className="space-y-4">
      <LimitForm agents={lim.agents} depth={lim.depth} onSave={(agents, depth) => setLim({ agents, depth })} note="A swarm can never create more agents than this, however the work is divided. On a server the runtime enforces it before each agent is created." />
      <Box title="Budget ceilings by swarm">
        <table className="w-full text-left">
          <thead><tr><th className={th}>Swarm</th><th className={th}>Spent</th><th className={th}>Ceiling</th></tr></thead>
          <tbody>
            {live.map((w) => {
              const cap = budget[w.id] ?? w.budget;
              return (
                <tr key={w.id}>
                  <td className={td}><Link to={'/app/objective/' + w.id} className="block max-w-[30rem] truncate hover:underline">{w.objective}</Link></td>
                  <td className={td + ' num'}>${w.spent.toFixed(2)}</td>
                  <td className={td}>
                    <label className="flex items-center gap-1.5"><span className="sr-only">Budget ceiling for {w.objective}</span>$
                      <input type="number" min={Math.ceil(w.spent)} max={500} step={1} value={cap} onChange={(e) => { const v = e.target.valueAsNumber; if (v >= w.spent && v <= 500) setBudget((b) => ({ ...b, [w.id]: v })); }} className={input + ' num w-24'} />
                    </label>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="border-t border-line px-3.5 py-2.5 text-[12.5px] text-muted">Only you can raise a ceiling. A swarm that reaches it pauses and asks. A ceiling cannot go below what is already spent.</p>
      </Box>
      <DemoNote>Sample limits. Nothing is enforced in the demonstration</DemoNote>
    </div>
  );
}

/* ───────────────────────── External agents ───────────────────────── */

const TRUST: Trust[] = ['Blocked', 'Limited', 'Trusted'];
const TRUST_MEANS: Record<Trust, string> = {
  Blocked: 'Never contacted. Requests to it are refused.',
  Limited: 'Each piece of data needs your approval before it leaves.',
  Trusted: 'May receive the data listed without asking each time.',
};

/** Partner organizations: who may hand this server work, and whom its agents may call, under signed grants. */
function Partners() {
  const fed = useRemote(getFederation, 5000);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const said = (e: unknown) => setError(e instanceof Error ? e.message : String(e));
  const refresh = () => fed.state === 'ready' && fed.refresh();

  function add(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const field = (name: string) => String(data.get(name) ?? '').trim();
    setError('');
    addPartner({ domain: field('domain'), public_key: field('key'), url: field('url') || undefined }).then(() => { form.current?.reset(); refresh(); }, said);
  }

  return (
    <section className="mt-8" aria-labelledby="partners-title">
      <h2 id="partners-title" className="serif text-[19px]">Partner organizations</h2>
      <p className="mt-1 max-w-[70ch] text-ink-2">A partner's agents can hand this server an objective and follow it. Each call has to carry a grant the partner signed for this organization, so no token changes hands. What a partner starts always waits for your approval, and it sees only its own objectives.</p>
      <Remote r={fed} label="Loading partners">
        {(info) => {
          const key = JSON.stringify(info.public_key);
          return (
            <>
              <div className={panel + ' mt-4 p-3.5'}>
                <h3 className="font-semibold">Give this to a partner</h3>
                <dl className="mt-2 grid gap-x-4 gap-y-1.5 text-[13px] sm:grid-cols-[9rem_1fr]">
                  <dt className="text-muted">Your domain</dt><dd><code className="font-mono text-[12.5px]">{info.organization}</code></dd>
                  <dt className="text-muted">Your address</dt><dd><code className="font-mono text-[12.5px] break-all">{window.location.origin + info.endpoint}</code></dd>
                  <dt className="text-muted">Your public key</dt>
                  <dd className="flex flex-wrap items-start gap-2"><code className="min-w-0 grow basis-64 font-mono text-[11.5px] break-all">{key}</code><Button variant="quiet" size="sm" onClick={() => navigator.clipboard.writeText(key).then(() => setCopied(true), said)}>{copied ? 'Copied' : 'Copy key'}</Button></dd>
                </dl>
                {info.organization === 'mycel.workspace' && <p className="mt-2 text-[12px] text-muted">This is the default domain. Set MYCEL_ORG to a domain of your own before you work with another organization, so the two can be told apart.</p>}
              </div>
              <form ref={form} onSubmit={add} className={panel + ' mt-3 grid gap-2 p-3.5 sm:grid-cols-2'}>
                <h3 className="font-semibold sm:col-span-2">Add a partner</h3>
                <label className="text-[12.5px] text-ink-2">Their domain<input name="domain" required maxLength={120} placeholder="partner.example" className={input + ' mt-1 w-full'} /></label>
                <label className="text-[12.5px] text-ink-2">Their address, if your agents will call them<input name="url" type="url" maxLength={500} placeholder="https://mycel.partner.example/federation/mcp" className={input + ' mt-1 w-full'} /></label>
                <label className="text-[12.5px] text-ink-2 sm:col-span-2">Their public key<textarea name="key" required rows={2} maxLength={2000} placeholder='{"kty":"OKP","crv":"Ed25519","x":"...","kid":"..."}' className={input + ' mt-1 h-auto w-full py-1.5 font-mono text-[12px]'} /></label>
                <div className="flex flex-wrap items-center gap-3 sm:col-span-2"><Button type="submit">Add partner</Button>{error && <p role="alert" className="text-[12.5px] text-ember">{error}</p>}</div>
              </form>
              {info.partners.length > 0 && (
                <div className={panel + ' mt-3 overflow-x-auto'}>
                  <table className="w-full min-w-[44rem] text-left">
                    <thead><tr><th className={th}>Partner</th><th className={th}>Key</th><th className={th}>May do here</th><th className={th}>Your agents call it</th><th className={th}>Since</th><th className={th}><span className="sr-only">Actions</span></th></tr></thead>
                    <tbody>
                      {info.partners.map((p) => (
                        <tr key={p.domain}>
                          <td className={td + ' font-semibold'}>{p.domain}</td>
                          <td className={td}><code className="font-mono text-[11.5px]">{String(p.public_key.kid ?? '').slice(0, 16)}</code></td>
                          <td className={td}>Start and follow its own objectives, with your approval</td>
                          <td className={td}>{p.url ? <><span className="block max-w-[16rem] truncate">{p.url}</span><span className="block text-[12px] text-muted">Connect that address under <Link to="/app/connections" className="underline">Connections</Link> to use its tools.</span></> : 'No'}</td>
                          <td className={td + ' whitespace-nowrap text-muted'}>{ago(p.created_at)}</td>
                          <td className={td}><Button variant="danger" size="sm" onClick={() => window.confirm(`End the partnership with ${p.domain}? Its calls are refused from now on.`) && removePartner(p.domain).then(refresh, said)}>Remove</Button></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          );
        }}
      </Remote>
    </section>
  );
}

export function External() {
  const { org } = useOrg();
  const [trust, setTrust] = useState<Record<string, Trust>>({});
  const [revoked, setRevoked] = useState<string[]>([]);
  const services = useRemote(() => (org === 'demo' ? Promise.resolve<Integration[]>([]) : listIntegrations()), org === 'demo' ? 0 : 5000, org);
  if (org === 'local')
    return (
      <Page wide>
        <p className="max-w-[70ch] text-ink-2">Agents on this server reach outside parties through the services you connect. An agent can call a service only if its grant covers it, each call waits for your approval unless your policy allows it, and what comes back is treated as untrusted text.</p>
        <div className="mt-4">
          <Remote r={services} label="Loading connected services">
            {(list) => list.length === 0 ? <Empty title="No outside service is connected." action={<Button to="/app/connections">Connect a service</Button>}>Connect an MCP server or an API with an OpenAPI document, for example another Mycel or a partner's agent, and it is listed here with what it offers.</Empty> : (
              <div className={panel + ' overflow-x-auto'}>
                <table className="w-full min-w-[48rem] text-left">
                  <thead><tr><th className={th}>Service</th><th className={th}>Offers</th><th className={th}>Sign-in</th><th className={th}>Agents may call</th><th className={th}>Connected</th></tr></thead>
                  <tbody>
                    {list.map((it) => (
                      <tr key={it.name}>
                        <td className={td}><Link to="/app/connections" className="font-semibold hover:underline">{it.name}</Link><span className="block max-w-[18rem] truncate text-[12px] text-muted">{it.base ?? it.url} · {it.kind === 'openapi' ? 'OpenAPI' : 'MCP'}</span></td>
                        <td className={td}>{it.tools.length === 0 ? 'No tools' : <span className="flex max-w-[26rem] flex-wrap gap-1">{it.tools.map((t) => <code key={t.name} title={t.description} className="rounded-[4px] border border-line px-1 font-mono text-[11.5px]">{t.name}</code>)}</span>}</td>
                        <td className={td}>{it.has_token ? 'Token held by the server' : 'None'}</td>
                        <td className={td}><code className="font-mono text-[12px]">service://{it.name}/*</code><span className="block text-[12px] text-muted">after your approval</span></td>
                        <td className={td + ' whitespace-nowrap text-muted'}>{ago(it.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Remote>
        </div>
        <OutsideAis />
        <Partners />
      </Page>
    );
  const share = REQUESTS.filter((r) => r.kind === 'External data sharing');
  return (
    <Page wide>
      <p className="max-w-[70ch] text-ink-2">Agents from other organizations can help a swarm, but they are never trusted by default. You decide who is admitted and what each may receive. Whatever they send back is checked by one of your own agents before it is used.</p>
      <div className={panel + ' mt-4 overflow-x-auto'}>
        <table className="w-full min-w-[56rem] text-left">
          <thead><tr><th className={th}>Agent</th><th className={th}>Offers</th><th className={th}>Identity</th><th className={th}>May receive</th><th className={th}>Used</th><th className={th}>Trust</th></tr></thead>
          <tbody>
            {EXTERNAL.map((x) => {
              const t = trust[x.id] ?? x.trust;
              return (
                <tr key={x.id}>
                  <td className={td}><span className="font-semibold">{x.name}</span><span className="block text-[12px] text-muted">{x.org} · {x.protocol}</span></td>
                  <td className={td + ' max-w-[14rem] text-ink-2'}>{x.offers}</td>
                  <td className={td + ' max-w-[13rem]'}><Status status={x.identity} tone={/not|no agent/i.test(x.identity) ? (x.trust === 'Blocked' ? 'failed' : 'waiting') : 'done'} className="!whitespace-normal" /></td>
                  <td className={td + ' text-ink-2'}>{t === 'Blocked' ? 'Nothing' : x.receives}</td>
                  <td className={td + ' num whitespace-nowrap text-ink-2'}>{plural(x.calls, 'time')}<span className="block text-[12px] text-muted">{x.last}</span></td>
                  <td className={td}>
                    <Seg value={t} onChange={(v) => setTrust((o) => ({ ...o, [x.id]: v }))} options={TRUST} label={`Trust level for ${x.name}`} />
                    <span className="mt-1 block max-w-[15rem] text-[12px] text-muted">{TRUST_MEANS[t]}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Box title="Authority on loan">
          <ul>
            {GRANTS.map((g) => {
              const gone = revoked.includes(g.id);
              return (
                <li key={g.id} className="flex items-start gap-3 border-b border-line px-3.5 py-3 last:border-0">
                  <div className={'min-w-0 grow ' + (gone ? 'opacity-55' : '')}>
                    <p className="font-semibold">{g.to}</p>
                    <p className="text-ink-2">{g.scope}</p>
                    <p className="mt-0.5 text-[12px] text-muted">Granted by {g.from} · {gone ? 'Revoked just now' : `Expires: ${g.expires}`}</p>
                  </div>
                  {!gone && <Button size="sm" variant="danger" onClick={() => window.confirm(`Revoke this grant to ${g.to}? The agent loses it at once.`) && setRevoked((r) => [...r, g.id])}>Revoke</Button>}
                </li>
              );
            })}
          </ul>
        </Box>
        <Box title="Waiting to leave the organization" to="/app/inbox" more="Open inbox">
          {share.length === 0 ? <p className="p-4 text-ink-2">Nothing is waiting.</p> : (
            <ul>
              {share.map((r) => (
                <li key={r.id} className="border-b border-line px-3.5 py-3 last:border-0">
                  <p className="font-semibold">{r.title}</p>
                  <p className="text-ink-2">{r.consequences}</p>
                  <p className="mt-0.5 text-[12px] text-muted">Asked by {r.from} · {r.age} ago</p>
                </li>
              ))}
            </ul>
          )}
        </Box>
      </div>
      <DemoNote className="mt-4">Sample agents. Trust changes and revocations here change nothing real</DemoNote>
    </Page>
  );
}

/* ───────────────────────── Self-healing ───────────────────────── */

export function Healing() {
  const { org } = useOrg();
  const demo = org === 'demo';
  const runs = useRuns();
  const [auto, setAuto] = useState(true);
  const [tries, setTries] = useState(3);
  const repairs = demo ? REQUESTS.filter((r) => /repair/i.test(r.kind)) : [];
  // Local server: recoveries an evaluator accepted and kept as a skill for later runs.
  const fixes = useRemote(async () => (demo ? { kept: 0, waiting: 0 } : { kept: (await listSkills()).length, waiting: (await listPendingApprovals()).filter((a) => a.action === 'skill.promote').length }), demo ? 0 : 5000, org);
  const { kept, waiting } = fixes.state === 'ready' ? fixes.data : { kept: 0, waiting: 0 };
  return (
    <Page wide>
      <Remote r={runs} label="Loading recoveries">
        {(list) => {
          const all = incidentsOf(list);
          const broke = all.filter((i) => !i.prevented);
          return (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Tile label="Failures detected" value={String(broke.length)} note="Tools or services that stopped answering" to="/app/activity" />
                <Tile label="Recovered" value={String(broke.filter((i) => i.via).length)} note="The task continued another way" to="/app/work" />
                <Tile label="Avoided" value={String(all.length - broke.length)} note="A learned skill skipped the failure" to="/app/skills" />
                {demo ? <Tile label="Repairs to review" value={String(repairs.length)} note="Permanent fixes wait for you" to="/app/inbox" hot={repairs.length > 0} /> : waiting ? <Tile label="Fixes to review" value={String(waiting)} note="A recovery worked. Decide in the inbox whether to keep it." to="/app/inbox" hot /> : <Tile label="Fixes kept" value={String(kept)} note="Learned from a recovery. Review or forget them under Skills." to="/app/skills" />}
              </div>

              <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_22rem]">
                <Box title="Incidents">
                  {all.length === 0 ? (
                    <div className="p-4"><Empty title="No failures so far" action={demo ? undefined : <Button to="/app">Start an objective</Button>}>{demo ? 'When a tool fails mid-task, the recovery is recorded here.' : 'Start an objective with "Inject a failure" turned on to watch the server recover from one.'}</Empty></div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full min-w-[40rem] text-left">
                        <thead><tr><th className={th}>What failed</th><th className={th}>What happened next</th><th className={th}>Outcome</th><th className={th}>Swarm</th></tr></thead>
                        <tbody>
                          {all.map((i) => (
                            <tr key={i.key}>
                              <td className={td}><span className="font-semibold">{i.tool}</span>{!i.prevented && <span className="block font-mono text-[11.5px] text-ember">{i.error}</span>}</td>
                              <td className={td + ' text-ink-2'}>{i.prevented ? `A learned skill sent the work straight to ${i.via}.` : i.via ? `Rerouted to ${i.via}${i.attempts ? ` after ${plural(i.attempts, 'attempt')}` : ''}, inside the same permissions.` : 'No other permitted source was found.'}</td>
                              <td className={td}><Status status={i.prevented ? 'Avoided' : i.via ? 'Recovered' : 'Not recovered'} tone={i.via ? 'done' : 'failed'} /></td>
                              <td className={td}>{objectiveLink(i.run)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </Box>

                <div className="space-y-4">
                  <Box title="Recovery rules">
                    {demo ? (
                      <div className="space-y-3 p-3.5">
                        <label className="flex items-start gap-2.5"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} className="mt-0.5 size-4 accent-[var(--brand)]" /><span><span className="font-medium">Recover automatically</span><span className="block text-[12.5px] text-muted">Agents may switch to another source they are already allowed to use.</span></span></label>
                        <label className="block"><span className="font-medium">Attempts per failure</span><input type="number" min={1} max={10} value={tries} disabled={!auto} onChange={(e) => { const v = e.target.valueAsNumber; if (v >= 1 && v <= 10) setTries(v); }} className={input + ' num mt-1 block w-24 disabled:opacity-50'} /></label>
                        <p className="border-t border-line pt-3 text-[12.5px] text-muted">Two rules cannot be turned off: a recovery never widens permissions, and a permanent change to software always waits for a person.</p>
                      </div>
                    ) : (
                      <div>
                        <Fact label="Automatic recovery" value="On" tone="active" />
                        <Fact label="Attempts per failure" value="3" />
                        <Fact label="Permanent repairs" value="Not in this server yet" />
                        <p className="px-3.5 py-2.5 text-[12.5px] text-muted">These are fixed in the server for now. A recovery only reroutes to a capability the agent may already use.</p>
                      </div>
                    )}
                  </Box>
                  {repairs.length > 0 && (
                    <Box title="Proposed repairs" to="/app/inbox" more="Review">
                      <ul>
                        {repairs.map((r) => (
                          <li key={r.id} className="border-b border-line px-3.5 py-3 last:border-0">
                            <p className="font-semibold">{r.title}</p>
                            <p className="text-ink-2">{r.why}</p>
                            <Button to="/app/inbox" size="sm" className="mt-2">Review in inbox</Button>
                          </li>
                        ))}
                      </ul>
                    </Box>
                  )}
                </div>
              </div>
              {demo && <DemoNote className="mt-4">Sample incidents and rules</DemoNote>}
            </>
          );
        }}
      </Remote>
    </Page>
  );
}
