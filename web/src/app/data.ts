/** One place that decides, per screen, whether data comes from the Mycel server or the demonstration set. */
import { createContext, useContext, useEffect, useState } from 'react';
import { listAutomations, listEvents, listPendingApprovals, listWorkspaces, subscribeEvents, type Session, type WsEvent } from '../lib/api';
import { useRemote, type Remote } from '../lib/hooks';
import { SCENARIOS, type Scenario } from '../marketing/Scene';
import { WORK, type DemoWork, type WorkState } from './demo';
import { buildSwarm, demoEvents, ended, type GNode, type Swarm } from './swarm';

export type Org = 'local' | 'demo';
export const OrgCtx = createContext<{ org: Org; setOrg: (o: Org) => void }>({ org: 'demo', setOrg: () => {} });
export const useOrg = () => useContext(OrgCtx);

export const MeCtx = createContext<Session>({ required: false, signed_in: true, role: 'owner' });
export const useMe = () => useContext(MeCtx);
/** Whether this person may approve. The server checks it again. */
export const useDecides = () => {
  const { org } = useOrg();
  const { role } = useMe();
  return org === 'demo' || (role !== 'reader' && role !== 'member');
};

export interface Row extends Partial<Omit<DemoWork, 'id' | 'objective' | 'state'>> {
  id: string;
  objective: string;
  state: WorkState;
  created?: string;
  result?: string | null;
  /** Local server only: model tokens used and seconds run so far. */
  tokens?: number;
  seconds?: number;
  /** Local server only: you paused it. */
  held?: boolean;
}

const ready = <T,>(data: T): Remote<T> => ({ state: 'ready', data, refresh: () => {} });

export function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** A length of time in the largest unit that reads well. */
export function span(seconds: number) {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

export function every(seconds: number): string {
  if (seconds % 86400 === 0) return seconds === 86400 ? 'Every day' : `Every ${seconds / 86400} days`;
  if (seconds % 3600 === 0) return seconds === 3600 ? 'Every hour' : `Every ${seconds / 3600} hours`;
  if (seconds % 60 === 0) return `Every ${seconds / 60} min`;
  return `Every ${seconds} s`;
}

/** All work items: live objectives plus automations as scheduled work, or the demonstration list. */
export function useWork(): Remote<Row[]> {
  const { org } = useOrg();
  const live = useRemote(
    async (): Promise<Row[]> => {
      if (org === 'demo') return [];
      const [ws, approvals, autos] = await Promise.all([listWorkspaces(), listPendingApprovals(), listAutomations()]);
      const waiting = new Map<string, number>();
      for (const { workspace_id: id } of approvals) if (id) waiting.set(id, (waiting.get(id) ?? 0) + 1);
      const rows: Row[] = ws.map((w) => ({
        id: w.id,
        objective: w.objective,
        state: waiting.has(w.id) ? 'Awaiting input' : w.status === 'completed' ? 'Completed' : w.status === 'failed' ? 'Failed' : 'In progress',
        created: w.created_at,
        project: w.project ?? undefined,
        tokens: w.tokens,
        seconds: w.seconds,
        held: w.paused,
        result: w.result,
        decisions: waiting.get(w.id) ?? 0,
        deliverables: w.result ? 1 : 0,
        progress: w.status === 'completed' ? 1 : undefined,
      }));
      autos.filter((a) => a.enabled).forEach((a) => rows.push({ id: 'auto:' + a.id, objective: a.objective, state: 'Scheduled', due: every(a.interval_seconds) }));
      return rows;
    },
    org === 'demo' ? 0 : 3000,
    org,
  );
  return org === 'demo' ? ready<Row[]>(WORK) : live;
}

/* ───────────── demonstration runs ───────────── */

const SCENARIO_FOR: Record<string, number> = { demo: 4, 'demo-outage': 0, 'demo-spend': 1, 'demo-market': 2 };
export const demoScenario = (id: string): Scenario | undefined => (id in SCENARIO_FOR ? SCENARIOS[SCENARIO_FOR[id]] : undefined);

/** How far each demonstration run has played. Module-level, so leaving a workspace and returning keeps its place. */
const shown = new Map<string, number>();
const released = new Set<string>(); // approvals granted in this session

function capFor(row: DemoWork, events: WsEvent[]): number {
  const ask = events.findIndex((e) => e.kind === 'approval.requested') + 1;
  if (row.state === 'Awaiting input' && !released.has(row.id)) return ask;
  if (row.state === 'In progress' && !released.has(row.id)) return Math.min(ask - 1, Math.round(events.length * row.progress));
  return events.length;
}

export const releaseDemo = (id: string) => released.add(id);

export interface Run {
  events: WsEvent[];
  live: boolean;
  demo: boolean;
  /** demonstration only: let the run continue to the end */
  finish?: () => void;
}

export function useRun(id: string, hold = false): Run {
  const demo = id.startsWith('demo');
  const [events, setEvents] = useState<WsEvent[]>([]);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    setEvents([]);
    if (demo) return;
    return subscribeEvents(id, (ev) => setEvents((prev) => (prev.some((p) => p.seq === ev.seq) ? prev : [...prev, ev])));
  }, [id, demo]);

  const sc = demoScenario(id);
  const row = WORK.find((w) => w.id === id);
  const all = demo && sc ? demoEvents(sc) : [];
  const cap = demo && row ? capFor(row, all) : 0;
  const n = Math.min(cap, shown.get(id) ?? Math.max(0, cap - 6));

  useEffect(() => {
    if (!demo || hold || n >= cap) return;
    const t = setTimeout(() => {
      shown.set(id, n + 1);
      setTick((v) => v + 1);
    }, 1100);
    return () => clearTimeout(t);
  }, [demo, hold, id, n, cap, tick]);

  if (demo)
    return {
      events: all.slice(0, n),
      demo: true,
      live: n < cap,
      finish: () => {
        releaseDemo(id);
        setTick((v) => v + 1);
      },
    };
  return { events, demo: false, live: !ended(events) };
}

/* ───────────── fleet: every run in the workspace as one list ───────────── */

export interface RunView {
  id: string;
  objective: string;
  state: WorkState;
  events: WsEvent[];
  swarm: Swarm;
  when?: string;
}

/** Demonstration runs at the point each sample objective has reached. Static, so fleet screens do not animate. */
function demoRuns(): RunView[] {
  return WORK.flatMap((row) => {
    const sc = demoScenario(row.id);
    if (!sc) return [];
    const all = demoEvents(sc);
    const events = all.slice(0, capFor(row, all));
    return [{ id: row.id, objective: row.objective, state: row.state, events, swarm: buildSwarm(events), when: row.elapsed }];
  });
}

/** Every run with its swarm: recorded samples in the demonstration, real events from the server otherwise. */
export function useRuns(): Remote<RunView[]> {
  const { org } = useOrg();
  const work = useWork();
  const live = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listEvents()), org === 'demo' ? 0 : 4000, org);
  if (org === 'demo') return ready(demoRuns());
  if (work.state !== 'ready') return work;
  if (live.state !== 'ready') return live;
  const by = new Map<string, WsEvent[]>();
  for (const e of live.data) by.set(e.workspace_id, [...(by.get(e.workspace_id) ?? []), e]);
  return ready(
    work.data
      .filter((w) => by.has(w.id))
      .map((w) => ({ id: w.id, objective: w.objective, state: w.state, events: by.get(w.id)!, swarm: buildSwarm(by.get(w.id)!), when: w.created })),
  );
}

export type AgentState = 'Running' | 'Recovering' | 'Sleeping' | 'Finished' | 'Failed';
export interface AgentRow {
  key: string;
  run: RunView;
  node: GNode;
  state: AgentState;
}

const WORKERS = new Set(['agent', 'verifier', 'recovery', 'external']);

/** One row per agent across every run. An agent in a failed run that never finished is reported as failed. */
export function agentsOf(runs: RunView[]): AgentRow[] {
  return runs.flatMap((run) =>
    run.swarm.nodes
      .filter((n) => WORKERS.has(n.kind))
      .map((node) => ({
        key: `${run.id}/${node.id}`,
        run,
        node,
        state: (node.status === 'done' ? 'Finished' : run.state === 'Failed' || node.status === 'failed' ? 'Failed' : node.status === 'recovering' ? 'Recovering' : node.status === 'sleeping' ? 'Sleeping' : 'Running') as AgentState,
      })),
  );
}

export interface Incident {
  key: string;
  run: RunView;
  tool: string;
  error: string;
  /** how the task continued, or undefined while it is still broken */
  via?: string;
  attempts?: number;
  /** true when a learned skill avoided the failure altogether */
  prevented: boolean;
}

const tail = (id: unknown) => String(id ?? '').split(/[/:]/).pop() || 'unknown';

/** Failures and how each ended, read from healing events. */
export function incidentsOf(runs: RunView[]): Incident[] {
  const out: Incident[] = [];
  for (const run of runs) {
    let open: Incident | undefined;
    for (const e of run.events) {
      const p = (e.payload ?? {}) as Record<string, unknown>;
      if (e.kind === 'healing.failure_detected') {
        open = { key: `${run.id}/${e.seq}`, run, tool: tail(p.provider), error: String(p.error_code ?? 'error'), prevented: false };
        out.push(open);
      } else if (e.kind === 'healing.recovered' && open) {
        open.via = tail(p.rerouted_to);
        open.attempts = typeof p.attempts === 'number' ? p.attempts : undefined;
        open = undefined;
      } else if (e.kind === 'healing.skill_applied') {
        out.push({ key: `${run.id}/${e.seq}`, run, tool: 'A known failure', error: 'avoided', via: tail(p.provider), prevented: true });
      }
    }
  }
  return out;
}
