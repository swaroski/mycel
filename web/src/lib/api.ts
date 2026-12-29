export interface Workspace {
  id: string;
  objective: string;
  status: string;
  result: string | null;
  created_at: string;
  /** The project it is filed under, if any. */
  project: string | null;
  /** Model tokens it used, 0 until it ends. */
  tokens: number;
  /** From its start to its latest event. */
  seconds: number;
  /** Held by you: still running, with its agents waiting before their next step. */
  paused: boolean;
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
  project?: string;
  /** A model token limit of its own. The server's limit still holds. */
  max_tokens?: number;
  /** Files for its agents, content as base64. */
  attachments?: { name: string; content: string }[];
  /** One of the server's listed models, in place of its usual one. */
  model?: string;
  /** The only tools its agents get, by capability. Left out: every tool. */
  tools?: string[];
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
  /** The only project whose objectives get this note. Null: all of them. */
  project: string | null;
}

export async function listNotes(q: string): Promise<Note[]> {
  const res = await fetch(`/api/knowledge?q=${encodeURIComponent(q)}`);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function createNote(body: { title: string; content: string; project?: string }): Promise<{ id: string }> {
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

/** Tells a running objective's agents something. They see it at their next step. */
export async function steerObjective(id: string, text: string): Promise<void> {
  const res = await fetch(`/api/objectives/${encodeURIComponent(id)}/steer`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
  if (!res.ok) throw new Error(await res.text());
}

/** Holds a running objective before its agents' next step, or lets it go. */
export async function pauseObjective(id: string, paused: boolean): Promise<void> {
  const res = await fetch(`/api/objectives/${encodeURIComponent(id)}/pause`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ paused }) });
  if (!res.ok) throw new Error(await res.text());
}

/** Stops one running objective. It ends as failed at its next step. */
export async function cancelObjective(id: string): Promise<void> {
  const res = await fetch(`/api/objectives/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
  if (!res.ok) throw new Error(await res.text());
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
  /** Models an objective may ask for in place of the server's. */
  models: string[];
  capabilities: number;
}
export const getSystem = () => getJson<SystemStatus>('/api/system');

/** What the server trusts, allows, limits and sends out. */
export interface SecurityInfo {
  organization: string;
  /** Id of the key that signs grants. The key itself never leaves the server. */
  signing_key: string;
  grant_minutes: number;
  policies: { id: string; rules: { action: string; resource?: string | null; effect: 'allow' | 'deny' | 'approval' }[]; delegation: { max_depth?: number | null } }[];
  custom_policy: boolean;
  sandbox: 'bubblewrap' | 'none' | 'unavailable';
  max_tokens: number;
  max_steps: number;
  mail: { domain: string; outside: boolean } | null;
  runners: Record<string, string>;
  tools: string[];
}
export const getSecurity = () => getJson<SecurityInfo>('/api/security');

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

/** A service the operator connected, and the tools it said it has. */
export interface Integration {
  name: string;
  /** An MCP server, or an API described by an OpenAPI document. */
  kind: 'mcp' | 'openapi';
  /** The MCP endpoint, or the address of the OpenAPI document. */
  url: string;
  /** Where an OpenAPI service takes requests. */
  base: string | null;
  /** `arguments` are names, with a * after each required one. */
  tools: { name: string; description: string; arguments: string[] }[];
  created_at: string;
  /** Whether the server holds a token for it. The token itself is never sent here. */
  has_token: boolean;
  /** The tools the operator asked to keep, by name or by the start of a name and a *. Empty keeps them all. */
  only: string[];
}
export const listIntegrations = () => getJson<Integration[]>('/api/integrations');

/** Another organization this one works with. */
export interface Partner {
  domain: string;
  /** The key its grants are signed with, as a JWK. */
  public_key: { kid?: string } & Record<string, unknown>;
  /** Where it takes calls from us. Without one it can only call us. */
  url: string | null;
  created_at: string;
}
/** Who this organization is to others, and who it works with. */
export interface FederationInfo {
  organization: string;
  public_key: Record<string, unknown>;
  /** The path on this server that partners call. */
  endpoint: string;
  partners: Partner[];
}
export const getFederation = () => getJson<FederationInfo>('/api/federation');

export async function addPartner(body: { domain: string; public_key: string; url?: string }): Promise<Partner> {
  const res = await fetch('/api/federation/partners', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function removePartner(domain: string): Promise<void> {
  const res = await fetch(`/api/federation/partners/${encodeURIComponent(domain)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

/** Connects a service, or asks one already connected for its tools again. */
export async function connectIntegration(body: { url: string; name?: string; kind?: Integration['kind']; base?: string; tools?: string[] }): Promise<Integration> {
  const res = await fetch('/api/integrations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function removeIntegration(name: string): Promise<void> {
  const res = await fetch(`/api/integrations/${encodeURIComponent(name)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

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
  /** Where the agent's terminal runs, when that is a machine of its own. */
  machine: string | null;
  /** What this agent alone may use. */
  resources: string[];
}
export const listAgents = () => getJson<StandingAgent[]>('/api/agents');

/** Cuts an agent off at once and for good. */
/** One file in an agent's directory. */
export interface AgentFile {
  path: string;
  bytes: number;
  /** Seconds since 1970. */
  modified: number;
}
export const listAgentFiles = (name: string) => getJson<AgentFile[]>(`/api/agents/${encodeURIComponent(name)}/files`);
/** Where a file downloads from. The server always sends it as a download. */
export const agentFileUrl = (name: string, path: string) => `/api/agents/${encodeURIComponent(name)}/files/${path.split('/').map(encodeURIComponent).join('/')}`;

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

/* Solvers. */

export interface FlowStep {
  name: string;
  solver: string;
  /** Each role with a file of the flow, or `step.table` for what an earlier step made. */
  datasets: Record<string, string>;
  /** For a role that takes a table, the column it needs and the one that holds it. */
  columns: Record<string, Record<string, string>>;
  constraints: string[];
  parameters: Record<string, unknown>;
}

export interface SolverInfo {
  name: string;
  version: string;
  summary: string;
  objective: string;
  license: string;
  datasets: Record<string, { required: boolean; description: string; columns: string[]; optional_columns: string[]; folder?: boolean }>;
  constraints: Record<string, string>;
  /** Each as JSON schema. */
  parameters: Record<string, { type?: string; format?: string; enum?: string[]; anyOf?: { type?: string; format?: string }[]; default?: unknown; description?: string }>;
  limitations: string[];
  /** The tables in its answer that another solver can take. */
  outputs: Record<string, { description: string; columns: string[] }>;
  /** In a flow, the solvers it runs in turn. */
  steps: FlowStep[];
  /** Saved on this server, and so can be changed here. */
  saved_here?: boolean;
  /** Saved here with code of its own, where a flow has none. */
  written_here?: boolean;
  /** Why it cannot run on this server, if it cannot. */
  missing: string | null;
  example: unknown;
}

export interface Problem {
  objective: string;
  datasets: Record<string, string | string[]>;
  constraints: string[];
  parameters: Record<string, unknown>;
  seed: number;
}

export interface SolveRequest {
  solver: string;
  problem: Problem;
  /** Content as base64. */
  files: { name: string; content: string }[];
}

export interface SolveCheck {
  name: string;
  kind: string;
  passed: boolean | null;
  detail: string;
  required: boolean;
}

export type Metrics = Record<string, string | number | boolean | null>;

export interface SolveResult {
  status: string;
  summary: string;
  solution: Record<string, unknown>;
  metrics: Metrics;
  baseline: Metrics;
  verification: SolveCheck[];
  findings: { status: 'verified' | 'estimate' | 'assumption' | 'uncertain' | 'unverified'; text: string }[];
  alternatives: { name: string; metrics: Metrics; checks: SolveCheck[] }[];
  questions: string[];
  record: {
    solver_version: string;
    mycel_version: string;
    python: string;
    libraries: Record<string, string>;
    problem: Problem;
    inputs: Record<string, { path: string; sha256: string }>;
    solution_sha256: string;
    trace: SolveStep[];
    seconds: number;
    model_tokens: number;
  };
}

export interface SolveStep {
  step: string;
  at_seconds: number;
  detail: string;
}

export interface Solve {
  id: string;
  solver: string;
  objective: string;
  /** running, failed, cancelled, or the solver's own verdict. */
  status: string;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}
export type FullSolve = Solve & { steps: SolveStep[]; result: SolveResult | null };

export const listSolvers = () => getJson<{ installed: boolean; solvers: SolverInfo[] }>('/api/solvers');
export const solverExample = (name: string) => getJson<SolveRequest>(`/api/solvers/${encodeURIComponent(name)}/example`);
export const listSolves = () => getJson<Solve[]>('/api/solves');
export const getSolve = (id: string) => getJson<FullSolve>(`/api/solves/${id}`);
export const solveRequest = (id: string) => getJson<SolveRequest>(`/api/solves/${id}/request`);

async function send(url: string, method: string, body?: unknown): Promise<Response> {
  const res = await fetch(url, body === undefined ? { method } : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
  return res;
}
export const createSolve = (body: SolveRequest): Promise<{ id: string }> => send('/api/solves', 'POST', body).then((r) => r.json());
export const saveFlow = (flow: { name: string; summary: string; version?: string; steps: FlowStep[] }) => send(`/api/flows/${encodeURIComponent(flow.name)}`, 'PUT', flow);
/** A solver with its code: the manifest, and the text of each file. */
export interface WrittenSolver {
  manifest: Pick<SolverInfo, 'name' | 'version' | 'summary' | 'objective' | 'datasets' | 'constraints' | 'limitations'> & { entry: string; agent_brief: string; [key: string]: unknown };
  files: Record<string, string>;
}
export const solverSource = (name: string) => getJson<WrittenSolver>(`/api/solvers/${encodeURIComponent(name)}/source`);
export const saveSolver = (solver: WrittenSolver) => send(`/api/solvers/${encodeURIComponent(solver.manifest.name)}`, 'PUT', solver);
/** Removes a flow or a written solver that was saved on this server. */
export const removeSaved = (name: string) => send(`/api/solvers/${encodeURIComponent(name)}`, 'DELETE');
export const cancelSolve = (id: string) => send(`/api/solves/${id}/cancel`, 'POST');
export const deleteSolve = (id: string) => send(`/api/solves/${id}`, 'DELETE');
/** Checks a finished solve again, or solves its problem again and compares. */
export const recheckSolve = (id: string, how: 'verify' | 'replay'): Promise<SolveCheck[]> => send(`/api/solves/${id}/${how}`, 'POST').then((r) => r.json());
