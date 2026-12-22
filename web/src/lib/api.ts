export interface Workspace {
  id: string;
  objective: string;
  status: string;
  result: string | null;
  created_at: string;
}

export interface WsEvent {
  seq: number;
  kind: string;
  payload: unknown;
}

export async function listWorkspaces(): Promise<Workspace[]> {
  const res = await fetch('/api/objectives');
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function getWorkspace(id: string): Promise<Workspace> {
  const res = await fetch(`/api/objectives/${id}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function createObjective(body: {
  objective: string;
  inject_failure: boolean;
  require_approval: boolean;
}): Promise<{ id: string }> {
  const res = await fetch('/api/objectives', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export interface Connection {
  name: string;
  kind: string;
  status: string;
}

export async function listConnections(): Promise<Connection[]> {
  const res = await fetch('/api/connections');
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export interface Automation {
  id: string;
  objective: string;
  interval_seconds: number;
  enabled: boolean;
  last_run_at: string | null;
  created_at: string;
}

export async function listAutomations(): Promise<Automation[]> {
  const res = await fetch('/api/automations');
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function createAutomation(body: {
  objective: string;
  interval_seconds: number;
}): Promise<{ id: string }> {
  const res = await fetch('/api/automations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function toggleAutomation(id: string): Promise<void> {
  const res = await fetch(`/api/automations/${id}/toggle`, { method: 'POST' });
  if (!res.ok) throw new Error(await res.text());
}

export async function deleteAutomation(id: string): Promise<void> {
  const res = await fetch(`/api/automations/${id}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

export interface Note {
  id: string;
  title: string;
  content: string;
  created_at: string;
}

export async function listNotes(q: string): Promise<Note[]> {
  const res = await fetch(`/api/knowledge?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function createNote(body: { title: string; content: string }): Promise<{ id: string }> {
  const res = await fetch('/api/knowledge', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function deleteNote(id: string): Promise<void> {
  const res = await fetch(`/api/knowledge/${id}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

export interface AuditEvent {
  seq: number;
  event_type: string;
  timestamp: string;
  agent: string | null;
  action: string | null;
  resource: string | null;
  decision: string | null;
  reason_codes: string[];
  policy: string | null;
}

export async function listAudit(): Promise<AuditEvent[]> {
  const res = await fetch('/api/audit');
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export interface PendingApproval {
  id: string;
  workspace_id: string;
  objective: string;
  action: string;
  resource: string;
  reason: string;
  created_at: string;
  /** The exact command that runs if approved. Null on older requests. */
  command: string | null;
}

export async function listPendingApprovals(): Promise<PendingApproval[]> {
  const res = await fetch('/api/approvals');
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function decideApproval(id: string, approved: boolean): Promise<void> {
  const res = await fetch(`/api/approvals/${id}/decide`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved }),
  });
  if (!res.ok) throw new Error(await res.text());
}

/**
 * Parses the server's SSE stream by hand instead of the native EventSource,
 * because EventSource only dispatches named events to listeners registered
 * for that exact name ahead of time, and the server emits an open-ended set
 * of dotted event kinds (`agent.spawned`, `healing.recovered`, ...).
 */
export function subscribeEvents(id: string, onEvent: (event: WsEvent) => void): () => void {
  const controller = new AbortController();

  (async () => {
    let res: Response;
    try {
      res = await fetch(`/api/objectives/${id}/events`, { signal: controller.signal });
    } catch {
      return;
    }
    const reader = res.body?.getReader();
    if (!reader) return;
    const decoder = new TextDecoder();
    let buf = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      buf += decoder.decode(value, { stream: true });
      const blocks = buf.split('\n\n');
      buf = blocks.pop() ?? '';
      for (const block of blocks) {
        let kind = '';
        let seq = 0;
        let data = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) kind = line.slice(6).trim();
          else if (line.startsWith('id:')) seq = Number(line.slice(3).trim());
          else if (line.startsWith('data:')) data += line.slice(5).trim();
        }
        if (!kind || !data) continue;
        try {
          onEvent({ seq, kind, payload: JSON.parse(data) });
        } catch {
          // ignore malformed frame
        }
      }
    }
  })();

  return () => controller.abort();
}

/* ───────────── operations: system, fleet limits, registry, skills, memory ───────────── */

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export interface SystemStatus {
  ledger: { budget: { max_concurrent_agents: number; max_depth: number; max_total_cost: number }; active_agents: number; spent_cost: number };
  audit: { events: number; chain_valid: boolean };
  model_provider: string;
  capabilities: number;
}
export const getSystem = () => getJson<SystemStatus>('/api/system');

export async function setFleetLimits(body: { max_concurrent_agents: number; max_depth: number }): Promise<void> {
  const res = await fetch('/api/system/limits', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
}

export interface RegistryEntry {
  id: string;
  provider: string;
  capability: string;
  description: string;
  tags: string[];
  version: string;
}
export const listRegistry = () => getJson<RegistryEntry[]>('/api/registry');

/** An agent the server keeps between objectives. */
export interface StandingAgent {
  id: string;
  name: string;
  role: string;
  status: string;
  runs: number;
  created_at: string;
  last_active_at: string | null;
  /** The agent's own address, when the server has a mail domain. */
  email: string | null;
  /** What this agent alone may use. */
  resources: string[];
}
export const listAgents = () => getJson<StandingAgent[]>('/api/agents');

/** Cuts an agent off at once and for good. */
export async function retireAgent(name: string): Promise<void> {
  const res = await fetch(`/api/agents/${encodeURIComponent(name)}/retire`, { method: 'POST' });
  if (!res.ok) throw new Error(await res.text());
}

/** Events from recent objectives across the whole workspace, oldest first. */
export interface FleetEvent extends WsEvent {
  workspace_id: string;
  created_at: string;
}
export const listEvents = () => getJson<FleetEvent[]>('/api/events');

export interface Skill {
  name: string;
  active: boolean;
  version: number | null;
  steps: unknown;
  promoted_at: string | null;
  learned_in: string | null;
  reused: number;
  last_used_at: string | null;
}
export const listSkills = () => getJson<Skill[]>('/api/skills');

export async function forgetSkill(name: string): Promise<void> {
  const res = await fetch(`/api/skills/${encodeURIComponent(name)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

export interface Episode {
  task_id: string;
  objective: string;
  summary: string;
  recorded_at: string;
}
export const listEpisodes = () => getJson<Episode[]>('/api/memory');
