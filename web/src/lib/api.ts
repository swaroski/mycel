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
  /** What its model calls came to by the prices given to the server, if any were. */
  dollars: number | null;
  /** It ended before it was finished, and can go on from there. */
  can_continue: boolean;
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
  /** The same in seconds, from start to end. */
  max_seconds?: number;
  /** Files for its agents, content as base64. */
  attachments?: { name: string; content: string }[];
  /** One of the server's listed models, in place of its usual one. */
  model?: string;
  /** The only tools its agents get, by capability. Left out: every tool. */
  tools?: string[];
  /** An installed agent, whose brief they follow. */
  agent?: string;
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
  /** Null for a call from an outside AI, which is part of no objective. */
  workspace_id: string | null;
  /** The name of the key the outside AI used. */
  key: string | null;
  objective: string;
  action: string;
  resource: string;
  reason: string;
  created_at: string;
  /** The exact command that runs if approved. Null on older requests. */
  command: string | null;
  /** The service, the tool and its arguments, for a call to a connected service. */
  call: [string, string, unknown] | null;
}

/** What an outside AI signs in with. The key itself is only sent when it is made. */
export interface AccessKey {
  id: string;
  name: string;
  /** Null stands for every connected service. */
  services: string[] | null;
  created_at: string;
  revoked_at: string | null;
  last_used_at: string | null;
}
export interface OutsideCall {
  id: string;
  key: string;
  command: string;
  status: 'waiting' | 'approved' | 'running' | 'done' | 'failed' | 'unknown' | 'rejected';
  output: string | null;
  created_at: string;
  finished_at: string | null;
}
export const listKeys = () => getJson<AccessKey[]>('/api/keys');
export const listCalls = () => getJson<OutsideCall[]>('/api/calls');
export const createKey = async (body: { name: string; services: string[] }): Promise<{ name: string; key: string }> => (await postJson('/api/keys', body)).json();
export async function revokeKey(id: string): Promise<void> {
  const res = await fetch(`/api/keys/${encodeURIComponent(id)}`, { method: 'DELETE' });
  if (!res.ok) throw new Error(await res.text());
}

export type Role = 'reader' | 'member' | 'manager' | 'admin';
export interface Person {
  id: string;
  name: string;
  role: Role;
  created_at: string;
  joined_at: string | null;
  seen_at: string | null;
  removed_at: string | null;
}
/** Who this browser is signed in as. `required` is false on a server without an access token. */
export interface Session { required: boolean; signed_in: boolean; role?: Role | 'owner'; name?: string }
export const getSession = () => getJson<Session>('/api/session');
export const openSession = (by: { token: string } | { invitation: string }) => postJson('/api/session', by);
export const closeSession = () => fetch('/api/session', { method: 'DELETE' });
export const listPeople = () => getJson<Person[]>('/api/people');
export const addPerson = async (body: { name: string; role: Role }): Promise<{ person: Person; code: string }> => (await postJson('/api/people', body)).json();
/** Gives the code of a new link, if one was asked for. */
export const changePerson = async (id: string, to: { role: Role } | 'invite' | 'remove'): Promise<string | null> => (await (await postJson(`/api/people/${encodeURIComponent(id)}`, to)).json()).code;

export type RuleEffect = 'allow' | 'ask' | 'refuse';
export type RuleLimit = { argument: string } & ({ equal: string | number | boolean } | { most: string });
export interface Rule {
  id: string;
  service: string;
  tool: string;
  effect: RuleEffect;
  sentence: string;
  enabled: boolean;
  /** The tool is not what it was when the rule was made or last confirmed. */
  changed: boolean;
  /** The tool's arguments then, and now. Null when it is not connected. */
  arguments: string[];
  now: string[] | null;
  made_by: string;
  made_at: string;
  approval_id?: string | null;
  uses: number;
  last_used_at: string | null;
}
export const listRules = () => getJson<Rule[]>('/api/rules');

async function postJson(path: string, body: unknown): Promise<Response> {
  const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
  return res;
}
export const createRule = (rule: { service: string; tool: string; effect: RuleEffect; limits: RuleLimit[]; approval_id?: string }) => postJson('/api/rules', rule);
export const editRule = (id: string, set: 'on' | 'off' | 'confirm') => postJson(`/api/rules/${encodeURIComponent(id)}`, { set });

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

/** Goes on with an objective that failed or was cut off by a restart. */
export async function continueObjective(id: string): Promise<void> {
  const res = await fetch(`/api/objectives/${encodeURIComponent(id)}/continue`, { method: 'POST' });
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
  /** The most dollars one objective may cost, and whether models have prices here. */
  max_cost: number | null;
  max_seconds: number | null;
  priced: boolean;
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
  kind: 'mcp' | 'openapi' | 'connector';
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
export async function connectIntegration(body: { url: string; name?: string; kind?: 'mcp' | 'openapi'; base?: string; tools?: string[] }): Promise<Integration> {
  const res = await fetch('/api/integrations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

/** A computer that runs the connector beside an old program. */
export interface Connector {
  service: string;
  /** Null until a computer has used the pairing code. */
  paired_at: string | null;
  last_seen_at: string | null;
  online: boolean;
}
export const listConnectors = () => getJson<Connector[]>('/api/connectors');
/** A one-time code, good for ten minutes. */
export const connectorCode = async (service: string): Promise<string> => (await (await postJson('/api/connectors', { service })).json()).code;

/** How a service is signed in to. The tokens themselves never leave the server. */
export interface SignInSetup {
  authorize_url: string;
  token_url: string;
  revoke_url: string | null;
  client_id: string;
  scopes: string;
}
export interface SignIn extends SignInSetup {
  service: string;
  has_secret: boolean;
  state: 'signed_out' | 'signed_in' | 'again';
  changed_at: string;
}
export const listSignIns = () => getJson<{ return_address: string | null; missing: string | null; sign_ins: SignIn[] }>('/api/sign-ins');
async function signIn(service: string, method: string, body?: SignInSetup): Promise<Response> {
  const res = await fetch(`/api/sign-ins/${encodeURIComponent(service)}`, { method, ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) });
  if (!res.ok) throw new Error(await res.text());
  return res;
}
export const setUpSignIn = async (service: string, setup: SignInSetup): Promise<void> => void (await signIn(service, 'PUT', setup));
/** The address of the service's own sign-in page. */
export const startSignIn = async (service: string): Promise<string> => (await (await signIn(service, 'POST')).json()).url;
/** Whether the service confirmed that it ended the tokens. Null when there was nothing to ask. */
export const signOut = async (service: string): Promise<boolean | null> => (await (await signIn(service, 'DELETE')).json()).revoked;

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
  /** The heading it is listed under. */
  area: string;
  objective: string;
  license: string;
  datasets: Record<string, { required: boolean; description: string; columns: string[]; optional_columns: string[]; folder?: boolean }>;
  constraints: Record<string, string>;
  /** What it tries for and gives up where it has to. */
  preferences?: Record<string, string>;
  /** The ways it tries, and which is the simple one the others are compared with. */
  strategies?: Record<string, string>;
  compared_with?: string | null;
  /** Each as JSON schema. */
  parameters: Record<string, { type?: string; format?: string; enum?: string[]; anyOf?: { type?: string; format?: string }[]; default?: unknown; description?: string }>;
  limitations: string[];
  /** What its author's benchmark came to, if one came with it. */
  benchmark?: { version: string; about: string; summary: Record<string, string | number | boolean | null> } | null;
  /** The tables in its answer that another solver can take. */
  outputs: Record<string, { description: string; columns: string[] }>;
  /** The output tables whose rows are problems to deal with. */
  detects?: Record<string, unknown>;
  /** The table of an answer from elsewhere, for a solver that can check one. */
  answer?: { description: string; columns: string[]; optional_columns: string[] } | null;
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
  /** An answer from elsewhere, to be checked instead of worked out. */
  answer?: string;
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
  /** What somebody has to deal with. Missing in results from before solvers looked for it. */
  problems?: unknown[];
  alternatives: { name: string; metrics: Metrics; checks: SolveCheck[] }[];
  questions: string[];
  /** Set when an event started this solve. */
  watch?: { id: string; state: string; detail: string };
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

/** What a department looks at. */
export interface Pack { name: string; version: string; title: string; about: string; checks: { solver: string; asks: string }[]; playbooks: Record<string, string[]>; then: Record<string, string> }
export const listSolvers = () => getJson<{ installed: boolean; solvers: SolverInfo[]; packs?: Pack[] }>('/api/solvers');
/** An agent or a tool added with `mycel install`. `missing` says why it cannot be used. */
export interface Package { kind: 'agent' | 'tool' | ''; name: string; version: string; summary: string; missing: string | null; brief?: string; tools?: string[]; service?: 'mcp' | 'openapi' | null; url?: string; base?: string }
export const listPackages = () => getJson<Package[]>('/api/packages');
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

/** Solvers for a problem described in plain words, best first, with limits for the first. */
export const draftSolve = (text: string): Promise<{ solvers: string[]; constraints: string[]; by_model: boolean }> => send('/api/solves/draft', 'POST', { text }).then((r) => r.json());
/** A plan in force, and what the latest news did to it. */
export interface Watch { id: string; name: string; solver: string; plan: string; latest: string; running: string | null; state: string; detail: string; created_at: string; last_at: string | null }
export const listWatches = () => getJson<Watch[]>('/api/watches');
export const createWatch = (solve: string, name: string): Promise<{ id: string; path: string; token: string }> => send('/api/watches', 'POST', { solve, name }).then((r) => r.json());
/** What one piece of news did to a watched plan, with the numbers of the best plan at that moment. */
export interface WatchEvent { solve: string; at: string; state: string; detail: string; metrics: Record<string, number> }
export const watchHistory = (id: string) => getJson<WatchEvent[]>(`/api/watches/${id}/history`);
export const removeWatch = (id: string) => send(`/api/watches/${id}`, 'DELETE');
export const acceptPlan = (id: string, plan: string) => send(`/api/watches/${id}/accept`, 'POST', { plan });
/** What the search for a new solver came to. Nothing in it is saved. */
export interface Discovery {
  plan: { question?: string; decisions?: string[]; limits?: string[]; goal?: string; assumptions?: string[]; scenarios?: string[]; methods?: { name: string; why: string }[] };
  /** Set when nothing was made yet: a solver that is here already, or facts only the person has. */
  existing?: string;
  missing?: { question: string; assumption: string }[];
  written?: WrittenSolver;
  checks?: SolveCheck[];
  answer?: SolveResult | null;
  ended?: string | null;
  trace: SolveStep[];
  dollars: number | null;
}
/** Has a model write and test a solver. Without `answers`, it may come back with questions first. */
export const discover = (text: string, answers?: { question: string; answer: string }[]): Promise<{ id: string }> => send('/api/discover', 'POST', { text, answers }).then((r) => r.json());
/** Solvers that compete on hidden problems, and how each did. */
export interface ChallengeEntry { solver: string; version: string; passed: number; problems: number; behind: number | null; seconds: number; repeatable: boolean; failures: string[] }
export interface Challenge { id: string; title: string; judge: string; goal: string; better: 'lower' | 'higher'; simple: number | null; problems: number; /** Which names were made up. */ names: string; entries: ChallengeEntry[] }
export const listChallenges = () => getJson<Challenge[]>('/api/challenges');
export const setChallenge = (solve: string, title: string, goal: string, better: string, anonymous: boolean): Promise<{ id: string }> => send('/api/challenges', 'POST', { solve, title, goal, better, anonymous }).then((r) => r.json());
export const removeChallenge = (id: string) => send(`/api/challenges/${id}`, 'DELETE');
export const enterChallenge = (id: string, solver: string) => send(`/api/challenges/${id}/enter`, 'POST', { solver });
/** Has the model invent a method for a challenge. It is followed like a solve. */
export const evolveChallenge = (id: string): Promise<{ id: string }> => send(`/api/challenges/${id}/evolve`, 'POST').then((r) => r.json());
/** One solve with one limit moved, and how far each number is from the answer as asked. */
export interface Trial { limit: string; given: number; tried: number; status: string; metrics: Record<string, number>; change: Record<string, number>; time_limited: boolean }
/** Solves a finished solve again with each limit a tenth tighter and looser. */
export const moveLimits = (id: string): Promise<{ status: string; metrics: Record<string, number>; trials: Trial[] }> => send(`/api/solves/${id}/sensitivity`, 'POST').then((r) => r.json());
/** What a what-if run may change. */
export interface Facts { limits: { name: string; op: string; value: number }[]; tables: Record<string, { numbers: string[]; names: Record<string, string[]> }> }
export const solveFacts = (id: string) => getJson<Facts>(`/api/solves/${id}/facts`);
/** The best answer once some facts are different, and what becomes of the plan made before. */
export interface Scenario { name: string; status: string; summary: string; metrics: Record<string, number>; change: Record<string, number>; time_limited: boolean; holds: boolean | null; breaks: string[]; kept: Record<string, number> }
export const whatIf = (id: string, scenarios: Record<string, string[]>): Promise<{ status: string; metrics: Record<string, number>; scenarios: Scenario[] }> => send(`/api/solves/${id}/whatif`, 'POST', scenarios).then((r) => r.json());
/** How a solver did in the solves kept here, and what to change. */
export interface Lesson { solver: string; runs: number; solved: number; median_seconds: number; advice: string[] }
export const listLessons = () => getJson<Lesson[]>('/api/lessons');
/** Starts a solve that reads the tool calls of the agents here. */
export const reviewAgents = (): Promise<{ id: string }> => send('/api/agents/review', 'POST').then((r) => r.json());

/* Policy changes for an insurance agency. */

export type ChangeStatus = 'reading' | 'question' | 'filling' | 'code' | 'waiting' | 'approved' | 'submitting' | 'unclear' | 'done' | 'stopped' | 'dropped';
export interface ChangeField { name: string; label: string; is: 'vin' | 'date' | 'address' | 'amount' | 'year' | 'text'; required: boolean }
export interface ChangeKind { name: string; label: string; fields: ChangeField[] }
export interface ChangeShort { id: string; status: ChangeStatus; sentence: string; from: string; created_at: string; insurer: string | null }
/** The desk, with every change in short. Off until the server knows the agency's staff. */
export interface ChangeDesk {
  on: boolean;
  /** The made-up insurer is there to try things on. */
  practice: boolean;
  staff: string[];
  insurers: string[];
  kinds: ChangeKind[];
  /** Where staff forward requests, when the server has a mail domain. */
  address: string | null;
  sends_mail: boolean;
  browser: boolean;
  changes: ChangeShort[];
}
export interface AgencyPolicy { number: string; insurer: string; client: string; email: string; line: string }
export type ValueFrom = 'client' | 'not_stated' | 'staff' | 'remembered';
export interface ChangeValue { value: string; from: ValueFrom; said: string; quote: string; note: string }
export interface Letter { to: string; subject: string; body: string; sent_at: string | null; sent_by: string | null }
export interface PolicyChange {
  id: string;
  status: ChangeStatus;
  created_at: string;
  from: string;
  subject: string;
  body: string;
  kind: string;
  policy: AgencyPolicy | null;
  maybe: AgencyPolicy[];
  values: Record<string, ChangeValue>;
  options: Record<string, string[]>;
  notice: string;
  approval: { by: string; at: string } | null;
  confirmation: { number: string; in_force: boolean; page: string; at: string; by: string | null } | null;
  question: Letter | null;
  reply: Letter | null;
  log: { at: string; who: string; what: string }[];
  sentence: string;
  /** Stands for exactly what `rows` shows. An approval has to name it. */
  fingerprint: string;
  missing: string[];
  /** The insurer's form as its page holds it. `wanted` is there when the page made something else of a value. */
  rows: { label: string; value: string; field: string | null; from: ValueFrom | null; quote: string | null; note: string | null; wanted: string | null }[];
  left_out: string[];
  starts_in_the_past: boolean;
}
export type ChangeAct =
  | { do: 'edit'; kind?: string; policy?: [insurer: string, number: string]; values?: Record<string, string>; remember?: string[] }
  | { do: 'approve'; form: string }
  | { do: 'code'; code: string }
  | { do: 'drop' }
  | { do: 'settle'; went_through: boolean; confirmation?: string }
  | { do: 'send'; letter: 'question' | 'reply'; body: string; by_hand: boolean };
export interface Correction { id: number; insurer: string; field: string; said: string; used: string; made_by: string; made_at: string }

export const listChanges = () => getJson<ChangeDesk>('/api/changes');
export const getChange = (id: string) => getJson<PolicyChange>(`/api/changes/${encodeURIComponent(id)}`);
export const createChange = (body: { by: string; subject: string; text: string }): Promise<{ id: string }> => send('/api/changes', 'POST', body).then((r) => r.json());
export const actOnChange = (id: string, by: string, act: ChangeAct) => send(`/api/changes/${encodeURIComponent(id)}`, 'POST', { by, ...act });
export const listPolicies = () => getJson<AgencyPolicy[]>('/api/policies');
export const setPolicies = (list: AgencyPolicy[]) => send('/api/policies', 'PUT', list);
export const listCorrections = () => getJson<Correction[]>('/api/corrections');
export const setCorrection = (id: number, used: string) => send(`/api/corrections/${id}`, 'PUT', { used });
export const forgetCorrection = (id: number) => send(`/api/corrections/${id}`, 'DELETE');

/* Problems the business has to deal with, from the finding to the proof that they are gone. */

export type ProblemState = 'DETECTED' | 'TRIAGED' | 'INVESTIGATING' | 'ROOT_CAUSE_IDENTIFIED' | 'SOLUTIONS_GENERATED' | 'SIMULATING' | 'AWAITING_APPROVAL' | 'EXECUTING' | 'VERIFYING' | 'RESOLVED' | 'MONITORING' | 'REOPENED' | 'BLOCKED' | 'ESCALATED' | 'DISMISSED' | 'FAILED';
export type Severity = 'critical' | 'high' | 'medium' | 'low';
export type Certainty = 'confirmed' | 'suspected' | 'opportunity';
export interface ProblemShort {
  id: string; version: number; state: ProblemState; title: string; kind: string; subject: string;
  /** Empty when a person wrote it down. */
  solver: string;
  department: string; certainty: Certainty; severity: Severity; amount: number | null; due: string | null; owner: string;
  entities: { type: string; name: string }[];
  times: number; first_at: string; latest_at: string; parent: string | null; merged_into: string | null; proved_by: 'run' | 'person' | null;
}
export interface ProblemList {
  problems: ProblemShort[];
  /** What is at stake in the open ones, each thing counted once. */
  exposure: Record<Certainty, number>;
  detectors: { name: string; summary: string }[];
}
export interface ProblemPlan { title: string; by: string; cost: number | null; gain: number | null; days: number | null; risk: 'low' | 'medium' | 'high' | null; reversible: boolean | null; note: string; /** The solve that worked it out. */ solve?: string | null }
export interface ProblemCause { at: string; by: string; text: string; because: string; against: string; verdict: 'open' | 'supported' | 'rejected'; judged: string }
type Signed = { at: string; by: string; note: string };
export interface BusinessProblem extends Omit<ProblemShort, 'first_at' | 'latest_at' | 'proved_by'> {
  criterion: string;
  first: { solve: string; at: string }; latest: { solve: string; at: string };
  rows: { table: string; row: Record<string, unknown> }[]; row_count: number;
  evidence: { at: string; by: string; supports: boolean; text: string; solve?: string }[];
  causes: ProblemCause[]; plans: ProblemPlan[]; chosen: number | null;
  approval: Signed | null; done: Signed | null; proof: { at: string; how: 'run' | 'person'; by: string; text: string; solve?: string } | null;
  gains: Gain[];
  /** How the pack of its department goes about it, and the solver that compares ways out. */
  playbook?: string[]; then?: string | null;
  links: { to: string; kind: 'depends_on' | 'caused_by' | 'related_to' }[];
  history: { at: string; by: string; from: ProblemState; to: ProblemState; note: string }[];
  next: ProblemState[]; near: ProblemShort[]; linked: ProblemShort[];
  work: { id: string; status: string; result: string | null; created_at: string; /** To find the cause, to carry out the plan, or to put back what that changed. */ for?: 'cause' | 'plan' | 'undo' }[];
  /** What agents changed outside while they carried out the plan. `certain` is false when the answer never came. */
  changes?: { objective: string; at: string; call: string; answer: string; certain: boolean }[];
  /** How far agents may go in its department, from 0 to 4. */
  level?: number;
  /** The most money the approved plan may move, and how much it has moved. */
  most?: string | null; moved?: string;
}
/** How far agents may go: 0 nothing, 1 look for causes, 2 also write plans, 3 also carry them out with every change approved, 4 within the rules. */
export interface Autonomy { other: number; departments: Record<string, number> }
export type ProblemAct = { act: string; [field: string]: unknown };

export const listProblems = () => getJson<ProblemList>('/api/problems');
export const getProblem = (id: string) => getJson<BusinessProblem>(`/api/problems/${encodeURIComponent(id)}`);
export const writeProblem = (body: { title: string; criterion: string; department: string; severity: Severity; amount: number | null; parts?: string[] }): Promise<{ id: string }> => send('/api/problems', 'POST', body).then((r) => r.json());
export const actOnProblem = (id: string, version: number, act: ProblemAct) => send(`/api/problems/${encodeURIComponent(id)}`, 'POST', { version, do: act });
export const investigateProblem = (id: string, version: number): Promise<{ objective: string }> => send(`/api/problems/${encodeURIComponent(id)}/investigate`, 'POST', { version }).then((r) => r.json());
export const carryOutPlan = (id: string, version: number): Promise<{ objective: string }> => send(`/api/problems/${encodeURIComponent(id)}/carry-out`, 'POST', { version }).then((r) => r.json());
export const undoPlan = (id: string, version: number): Promise<{ objective: string }> => send(`/api/problems/${encodeURIComponent(id)}/undo`, 'POST', { version }).then((r) => r.json());
export const getAutonomy = () => getJson<Autonomy>('/api/autonomy');
export const setAutonomy = (to: Autonomy): Promise<Autonomy> => send('/api/autonomy', 'PUT', to).then((r) => r.json());
export const trackProblems = (solve: string): Promise<{ new: number; again: number; reopened: number; resolved: number }> => send(`/api/solves/${encodeURIComponent(solve)}/problems`, 'POST').then((r) => r.json());

/* What dealing with problems brought, and the map of the business behind them. */

export type GainKind = 'saved' | 'recovered' | 'earned' | 'hours' | 'spent';
export interface Gain { at: string; by: string; kind: GainKind; amount: number; measured: string; from: string; until: string }
export interface Impact {
  measured: Record<GainKind | 'net', number>;
  no_longer_at_stake: { proved_by_a_check: number; seen_by_a_person: number };
  /** What approved plans of open problems are expected to bring. */
  promised: number;
  proved: number; came_back: number; median_days: number | null;
  /** The newest first. */
  months?: { month: string; found: number; proved: number; came_back: number; net: number; hours: number }[];
  entries: (Gain & { problem: string; title: string; department: string; proved_by: 'run' | 'person' })[];
}
export interface Thing { id: string; type: string; name: string; first_seen: string; last_seen: string; connections: number; problems: number; at_stake: number }
export interface ThingOne {
  id: string; type: string; name: string; first_seen: string; last_seen: string; at_stake: number; link_count: number;
  links: { id: string; type: string; name: string; problems: number; relation: string; outward: boolean; first_seen: string; last_seen: string; solve: string; place: string }[];
  problems: ProblemShort[];
}
export const getImpact = () => getJson<Impact>('/api/impact');
/** Open problems of more than one department that meet in one thing. */
export interface Case { thing: string; name: string; type: string; at_stake: number; departments: string[]; problems: string[] }
export const getMap = () => getJson<{ things: Thing[]; relations: number; cases: Case[] }>('/api/map');
export const getThing = (id: string) => getJson<ThingOne>(`/api/map/${encodeURIComponent(id)}`);
