/**
 * Swarm model: folds a stream of workspace events into a graph. The same
 * reducer reads live server events (thin payloads today) and the richer
 * demonstration scenario below, so the visualization has one code path.
 */
import type { FleetEvent, WsEvent } from '../lib/api';
import type { Scenario } from '../marketing/Scene';

export type NodeKind = 'objective' | 'user' | 'agent' | 'verifier' | 'recovery' | 'external' | 'tool' | 'knowledge';
export type NodeStatus = 'active' | 'sleeping' | 'done' | 'failed' | 'recovering';
export type EdgeKind = 'spawn' | 'message' | 'tool' | 'knowledge';

export interface ToolCall {
  seq: number;
  tool: string;
  what: string;
  ok: boolean;
  ms?: number;
  cost?: number;
}

export interface GNode {
  id: string;
  kind: NodeKind;
  label: string;
  status: NodeStatus;
  parent?: string;
  bornSeq: number;
  endSeq?: number;
  scopes: string[];
  capabilities: string[];
  budget?: number;
  cost: number;
  ms: number;
  tasks: string[];
  findings: string[];
  calls: ToolCall[];
  recovery: string[];
  org?: string;
}

export interface GEdge {
  id: string;
  a: string;
  b: string;
  kind: EdgeKind;
  count: number;
  lastSeq: number;
  broken?: boolean;
}

export interface Message {
  seq: number;
  from: string;
  to: string;
  text: string;
}

export interface Swarm {
  nodes: GNode[];
  edges: GEdge[];
  messages: Message[];
  lastSeq: number;
}

type Payload = Record<string, unknown>;
const str = (v: unknown, fallback = ''): string => (typeof v === 'string' ? v : fallback);
const num = (v: unknown): number => (typeof v === 'number' ? v : 0);
const list = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []);
const short = (id: string) => id.split(/[/:]/).pop() || id;

export function buildSwarm(events: WsEvent[]): Swarm {
  const nodes = new Map<string, GNode>();
  const edges = new Map<string, GEdge>();
  const messages: Message[] = [];
  let lastSeq = 0;

  const node = (id: string, kind: NodeKind, seq: number, label = short(id), parent?: string): GNode => {
    let n = nodes.get(id);
    if (!n) {
      n = { id, kind, label, status: 'active', parent, bornSeq: seq, scopes: [], capabilities: [], cost: 0, ms: 0, tasks: [], findings: [], calls: [], recovery: [] };
      nodes.set(id, n);
    }
    return n;
  };
  const edge = (a: string, b: string, kind: EdgeKind, seq: number): GEdge => {
    const id = kind === 'message' ? [a, b].sort().join('~') + ':m' : `${a}>${b}:${kind}`;
    let e = edges.get(id);
    if (!e) {
      e = { id, a, b, kind, count: 0, lastSeq: seq };
      edges.set(id, e);
    }
    e.count += 1;
    e.lastSeq = seq;
    return e;
  };
  const firstAgent = (pred: (n: GNode) => boolean) => [...nodes.values()].find((n) => n.kind !== 'tool' && n.kind !== 'objective' && n.kind !== 'user' && pred(n));

  node('you', 'user', 0, 'You');
  for (const ev of events) {
    const p = (ev.payload ?? {}) as Payload;
    const seq = ev.seq;
    lastSeq = seq;
    switch (ev.kind) {
      case 'objective.received': {
        const o = node('objective', 'objective', seq, 'Objective', 'you');
        o.tasks.push(str(p.objective));
        o.scopes = list(p.scopes);
        o.budget = num(p.budget) || undefined;
        edge('you', 'objective', 'spawn', seq);
        break;
      }
      case 'discovery':
        for (const f of Array.isArray(p.found) ? (p.found as Payload[]) : []) {
          const id = 'tool:' + str(f.provider, str(f.id));
          const t = node(id, 'tool', seq, str(f.label, short(str(f.provider, str(f.id)))));
          t.status = 'sleeping';
          t.capabilities = [str(f.capability)].filter(Boolean);
        }
        break;
      case 'agent.spawned': {
        const id = str(p.id);
        const kind = (str(p.kind) as NodeKind) || 'agent';
        const parent = str(p.parent, 'objective');
        const role = str(p.role);
        const n = node(id, kind, seq, str(p.label, role ? `${role[0].toUpperCase()}${role.slice(1)} agent` : short(id)), parent);
        n.scopes = list(p.scopes);
        n.capabilities = list(p.capabilities);
        n.budget = num(p.budget) || undefined;
        n.org = str(p.org) || undefined;
        if (p.task) n.tasks.push(str(p.task));
        edge(parent, id, 'spawn', seq);
        break;
      }
      case 'agent.task_claimed': {
        const n = nodes.get(str(p.worker));
        if (n) n.tasks.push(str(p.task, 'Claimed the execution task'));
        break;
      }
      case 'agent.task_verified': {
        const n = nodes.get(str(p.verifier));
        if (n) n.findings.push(str(p.note, 'Verified the task result'));
        const worker = nodes.get(str(p.worker));
        if (worker && p.result) worker.findings.push(str(p.result));
        break;
      }
      case 'agent.message': {
        const from = str(p.from);
        const to = str(p.to);
        if (!nodes.has(from) || !nodes.has(to)) break;
        messages.push({ seq, from, to, text: str(p.text) });
        edge(from, to, 'message', seq);
        if (p.finding) nodes.get(from)!.findings.push(str(p.text));
        break;
      }
      case 'agent.status': {
        const n = nodes.get(str(p.id));
        if (n) {
          n.status = str(p.status) as NodeStatus;
          if (n.status === 'done') n.endSeq = seq;
        }
        break;
      }
      case 'knowledge.shared': {
        const k = node('knowledge', 'knowledge', seq, 'Shared knowledge');
        k.findings.push(str(p.note));
        if (nodes.has(str(p.agent))) edge(str(p.agent), 'knowledge', 'knowledge', seq);
        break;
      }
      case 'objective.decomposed': {
        const n = nodes.get(str(p.by));
        const tasks = list(p.tasks);
        if (n) n.tasks.push(`Split the objective into ${tasks.length} ${tasks.length === 1 ? 'task' : 'tasks'}`);
        break;
      }
      case 'objective.replanned': {
        nodes.get(str(p.by))?.tasks.push(`Planned another way: ${list(p.tasks).map((t) => str(t)).join('; ')}`);
        break;
      }
      case 'agent.task_rejected': {
        const n = nodes.get(str(p.verifier));
        if (n) n.findings.push(`Rejected a result: ${str(p.task)}`);
        break;
      }
      case 'model.plan': {
        const n = nodes.get(str(p.agent)) ?? firstAgent((a) => a.label === 'Worker agent') ?? nodes.get('objective');
        n?.tasks.push('Plan: ' + str(p.command));
        break;
      }
      case 'tool.executed': {
        const toolId = 'tool:' + str(p.provider, str(p.tool));
        const t = node(toolId, 'tool', seq);
        t.status = 'active';
        const agent = nodes.get(str(p.agent)) ?? firstAgent((a) => a.label === 'Worker agent') ?? firstAgent(() => true);
        if (agent) {
          agent.calls.push({ seq, tool: t.label, what: str(p.command, str(p.what)), ok: p.ok !== false, ms: num(p.ms) || undefined, cost: num(p.cost) || undefined });
          agent.cost += num(p.cost);
          agent.ms += num(p.ms);
          edge(agent.id, toolId, 'tool', seq);
        }
        break;
      }
      case 'healing.failure_detected': {
        const toolId = 'tool:' + str(p.provider);
        const t = node(toolId, 'tool', seq);
        t.status = 'failed';
        t.recovery.push(`Failed with ${str(p.error_code, 'an error')}`);
        const agent = nodes.get(str(p.agent)) ?? firstAgent((a) => a.label === 'Worker agent') ?? firstAgent(() => true);
        if (agent) {
          agent.status = 'recovering';
          agent.recovery.push(`${t.label} failed: ${str(p.error_code, 'error')}`);
          agent.calls.push({ seq, tool: t.label, what: str(p.error_code, 'failed'), ok: false });
          edge(agent.id, toolId, 'tool', seq).broken = true;
        }
        break;
      }
      case 'healing.recovered': {
        const toolId = 'tool:' + str(p.rerouted_to);
        const t = node(toolId, 'tool', seq);
        t.status = 'active';
        const agent = [...nodes.values()].find((n) => n.status === 'recovering');
        if (agent) {
          agent.status = 'active';
          agent.recovery.push(`Rerouted to ${t.label} after ${num(p.attempts) || 1} attempt(s)`);
          edge(agent.id, toolId, 'tool', seq);
        }
        break;
      }
      case 'healing.skill_applied':
      case 'learning.skill_reused':
      case 'learning.skill_promoted': {
        const k = node('knowledge', 'knowledge', seq, 'Shared knowledge');
        k.findings.push(
          ev.kind === 'learning.skill_promoted'
            ? `Skill promoted: ${str(p.name)} v${num(p.version)}`
            : ev.kind === 'learning.skill_reused'
              ? `Skill reused: ${str(p.name)} v${num(p.version)}`
              : `Learned recovery applied, routing to ${short(str(p.provider))}`,
        );
        edge('objective', 'knowledge', 'knowledge', seq);
        break;
      }
      case 'result.delivered':
      case 'objective.completed':
        for (const n of nodes.values()) {
          if (n.kind === 'tool' || n.kind === 'knowledge' || n.kind === 'user') continue;
          if (n.status !== 'failed') {
            n.status = 'done';
            n.endSeq ??= seq;
          }
        }
        break;
      case 'objective.failed':
      case 'objective.continued': {
        const o = nodes.get('objective');
        if (o) o.status = ev.kind === 'objective.failed' ? 'failed' : 'active';
        break;
      }
    }
  }
  return { nodes: [...nodes.values()], edges: [...edges.values()], messages, lastSeq };
}

/** How a run ended, or null while it is going. One that failed can be continued. */
export const ended = (events: WsEvent[]) => {
  const last = events.findLast((e) => ['objective.completed', 'objective.failed', 'objective.continued'].includes(e.kind))?.kind;
  return last === 'objective.completed' ? 'completed' : last === 'objective.failed' ? 'failed' : null;
};

/** What a person is asked to allow, with the exact command or page. Null when the request names neither. */
export function approvalAsk(p: { action?: unknown; command?: unknown; resource?: unknown }): { what: string; detail: string } | null {
  if (!p.command) return null;
  if (p.action === 'web.fetch' || p.action === 'browser.read') return { what: 'read this web page', detail: str(p.resource) };
  if (p.action === 'web.download') return { what: 'save this file from the web into its directory', detail: str(p.resource) };
  if (p.action === 'mail.send') {
    // The command is "mail recipient | subject | body", with \n written out for a line break.
    const [to = '', subject = '', ...body] = str(p.command).replace(/^mail\s+/, '').split('|').map((part) => part.trim());
    return { what: 'send this email from its own address', detail: `To: ${to}\nSubject: ${subject}\n\n${body.join(' | ').replaceAll('\\n', '\n')}` };
  }
  if (p.action === 'browser.fill_secret') return { what: 'fill a stored secret into the page its browser has open (you see its name, never its value)', detail: str(p.command) };
  if (p.action === 'integration.call') {
    // The command is "use service.tool | {arguments}".
    const [call = '', ...args] = str(p.command).replace(/^use\s+/, '').split('|');
    return { what: `call ${call.trim()}, a tool of a service you connected`, detail: args.join('|').trim() || '{}' };
  }
  if (p.action === 'solver.run') {
    // The command is "solve solver | {problem}".
    const [solver = '', ...problem] = str(p.command).replace(/^solve\s+/, '').split('|');
    return { what: `run the ${solver.trim()} solver on its files`, detail: problem.join('|').trim() };
  }
  if (p.action === 'watch.tell') return { what: 'pass this news to a watched plan', detail: str(p.command).replace(/^tell\s+\S+\s*\|\s*/, '') };
  if (p.action === 'problem.note') return { what: 'write on a problem that is being followed', detail: str(p.command).replace(/^case\s+\S+\s*\|\s*/, '') };
  if (p.action === 'skill.promote') return { what: 'keep this fix for later objectives', detail: str(p.command) };
  if (p.action === 'browser.act') return { what: 'do this on the page its browser has open', detail: str(p.command) };
  return { what: 'run this command in its sandbox', detail: str(p.command) };
}

/** What each tool lets an agent do, by capability. */
export const TOOL_NAMES: Record<string, string> = { 'tool.shell_exec': 'Run a command in its terminal', 'web.fetch': 'Read a web page', 'web.download': 'Save a file from the web', 'browser.read': 'Open a page in its browser', 'browser.act': 'Click or type in a page', 'browser.fill_secret': 'Fill in a stored secret', 'mail.read': 'Read its inbox', 'mail.send': 'Send an email', 'integration.call': 'Use a connected service', 'solver.run': 'Run a solver on its files', 'watch.tell': 'Send news to a watched plan', 'problem.note': 'Write on a problem' };

/** A short title for a request waiting on a person. */
export function approvalTitle(action: string): string {
  return ({ 'web.fetch': 'Read a web page', 'web.download': 'Save a file from the web', 'browser.read': 'Open a web page', 'browser.act': 'Click or type in a web page', 'browser.fill_secret': 'Use a stored secret', 'mail.send': 'Send an email', 'integration.call': 'Use a connected service', 'solver.run': 'Run a solver', 'watch.tell': 'Send news to a watched plan', 'problem.note': 'Write on a problem', 'skill.promote': 'Keep a fix', 'tool.shell_exec': "Run a command in an agent's sandbox" } as Record<string, string>)[action] ?? `Allow ${action}`;
}

/** Plain-language line for the activity feed. */
export function describe(ev: WsEvent, labels: Map<string, string>): { text: string; tone: 'plain' | 'fail' | 'heal' | 'good' | 'ask' } {
  const p = (ev.payload ?? {}) as Payload;
  const name = (id: unknown) => labels.get(str(id)) ?? short(str(id));
  switch (ev.kind) {
    case 'objective.received': return { text: 'Objective accepted.', tone: 'plain' };
    case 'discovery': return { text: `Found ${Array.isArray(p.found) ? p.found.length : 0} capabilities that could help.`, tone: 'plain' };
    case 'policy.decision': return { text: `Permission check${p.agent ? ` for ${name(p.agent)}` : ''}: ${str(p.outcome).toLowerCase().replace(/_/g, ' ')}${/\s/.test(str(p.reason)) ? '. ' + str(p.reason) : ` (${str(p.reason)})`}`, tone: 'plain' };
    case 'agent.spawned': return { text: `${str(p.label, p.role ? `A ${str(p.role)} agent` : 'An agent')} joined${p.org ? ` from ${str(p.org)}` : ''}.`, tone: 'plain' };
    case 'objective.decomposed': return { text: `${name(p.by)} split the objective into ${list(p.tasks).length || 1} ${list(p.tasks).length > 1 ? 'tasks' : 'task'}.`, tone: 'plain' };
    case 'objective.replanned': return { text: `${name(p.by)} planned another way to do a task that failed: ${list(p.tasks).map((t) => str(t)).join('; ')}`, tone: 'heal' };
    case 'swarm.limited': return { text: `${num(p.workers)} of ${num(p.tasks)} workers started, because of a limit: ${str(p.reason)}. They share the tasks.`, tone: 'heal' };
    case 'agent.task_claimed': return { text: p.task ? `${name(p.worker)} took a task: ${str(p.task)}` : `${name(p.worker)} claimed a task.`, tone: 'plain' };
    case 'agent.stuck': return { text: `${name(p.agent)} made the same call three times with the same outcome, and was told to try something else: ${str(p.command)}`, tone: 'fail' };
    case 'agent.task_rejected': return { text: `${name(p.verifier)} rejected ${name(p.worker)}'s result.`, tone: 'fail' };
    case 'agent.task_verified': return { text: p.worker ? `${name(p.verifier)} verified ${name(p.worker)}'s result${p.result ? `: ${str(p.result)}` : '.'}` : `${name(p.verifier)} verified the result.`, tone: 'good' };
    case 'agent.message': return { text: `${name(p.from)} to ${name(p.to)}: ${str(p.text)}`, tone: 'plain' };
    case 'agent.status': return { text: `${name(p.id)} is ${str(p.status) === 'done' ? 'finished' : str(p.status)}.`, tone: 'plain' };
    case 'knowledge.shared': return { text: `${name(p.agent)} added to shared knowledge: ${str(p.note)}`, tone: 'plain' };
    case 'model.plan': return { text: p.agent ? `${name(p.agent)} plans: ${str(p.command)}` : `Plan: ${str(p.command)}`, tone: 'plain' };
    case 'tool.dry_run': return { text: `Would run, but did not: ${str(p.command)}`, tone: 'plain' };
    case 'tool.executed': return { text: `${short(str(p.provider, str(p.tool)))} ran: ${str(p.command, str(p.what))}`, tone: 'plain' };
    case 'healing.failure_detected': return { text: `${short(str(p.provider))} unavailable (${str(p.error_code)}).`, tone: 'fail' };
    case 'healing.recovered': return { text: `An alternative authorized source was found: ${short(str(p.rerouted_to))}. Task resumed.`, tone: 'heal' };
    case 'healing.skill_applied': return { text: `A learned recovery was applied, routing to ${short(str(p.provider))}.`, tone: 'heal' };
    case 'learning.skill_reused': return { text: `Reused skill ${str(p.name)} v${num(p.version)}.`, tone: 'good' };
    case 'learning.skill_promoted': return { text: `New skill validated: ${str(p.name)} v${num(p.version)}.`, tone: 'good' };
    case 'approval.requested': {
      const ask = approvalAsk(p);
      return { text: ask ? `Waiting for your approval to ${ask.what}: ${ask.detail}` : `Waiting for your approval: ${str(p.action)} on ${str(p.resource)}.`, tone: 'ask' };
    }
    case 'money.reserved': return { text: `${str(p.amount)} counted against the spending limit.`, tone: 'plain' };
    case 'money.refused': return { text: `Refused, because of the spending limit: ${str(p.why)}`, tone: 'fail' };
    case 'approval.decided': return { text: `Approval ${str(p.status)}.`, tone: 'good' };
    case 'steer.accepted': return { text: `You: ${str(p.text)}`, tone: 'plain' };
    case 'result.delivered': return { text: 'Result delivered.', tone: 'good' };
    case 'files.attached': return { text: `${name(p.agent)} was handed ${list(p.files).map((f) => str(f)).join(', ')}.`, tone: 'plain' };
    case 'operator.steered': return { text: `You told the agents: ${str(p.text)}`, tone: 'ask' };
    case 'grant.renewed': return { text: `${name(p.agent)}'s grant was renewed so it can keep working.`, tone: 'plain' };
    case 'operator.paused': return { text: 'You paused this objective. Its agents wait before their next step.', tone: 'ask' };
    case 'operator.resumed': return { text: 'You resumed this objective.', tone: 'plain' };
    case 'learning.skill_declined': return { text: `The fix ${str(p.name)} was not kept.`, tone: 'plain' };
    case 'model.usage': return { text: `Model use for this objective: ${num(p.tokens).toLocaleString('en')} ${p.limit ? `of ${num(p.limit).toLocaleString('en')} tokens allowed` : 'tokens'}${p.dollars === undefined ? '' : `, $${num(p.dollars).toFixed(4)}`}.`, tone: 'plain' };
    case 'knowledge.used': return { text: `Agents were given ${list(p.titles).length} saved ${list(p.titles).length === 1 ? 'note' : 'notes'}: ${list(p.titles).map((t) => str(t)).join(', ')}.`, tone: 'plain' };
    case 'agent.package_used': return { text: `The agents follow the brief of ${str(p.name)} ${str(p.version)}, which you chose.`, tone: 'plain' };
    case 'objective.continued': return { text: 'You continued this objective. Finished tasks stay finished, and the others go on from the calls already made.', tone: 'plain' };
    case 'objective.completed': return { text: 'Objective completed.', tone: 'good' };
    case 'objective.failed': return { text: `Objective failed: ${str(p.error)}`, tone: 'fail' };
    default: return { text: ev.kind, tone: 'plain' };
  }
}

/* ───────────── Demonstration runs (never presented as live) ───────────── */

const slug = (v: string) => v.toLowerCase().replace(/[^a-z0-9]+/g, '-');

/** A recorded-looking run built from a marketing scenario, so the app and the site tell the same stories. */
export function demoEvents(sc: Scenario): WsEvent[] {
  const t = sc.tools.map(slug);
  const [a0, a1, a2, a3, a4] = sc.agents;
  const c = sc.cost / 8;
  const spawn = (id: string, a: Scenario['agents'][number], extra: Payload = {}): [string, Payload] => ['agent.spawned', { id, label: a[0], task: a[1][0], scopes: ['data:read'], capabilities: [a[1][0]], budget: sc.budget / 5, ...extra }];
  const msg = (from: string, to: string, text: string, finding = false): [string, Payload] => ['agent.message', { from, to, text, finding }];
  const call = (agent: string, i: number, command: string, ms: number): [string, Payload] => ['tool.executed', { agent, provider: t[i], command, ms, cost: c }];
  const up = (v: string) => v.charAt(0).toUpperCase() + v.slice(1) + '.';
  const script: [string, Payload][] = [
    ['objective.received', { objective: sc.objective, scopes: ['data:read', 'documents:read', 'reports:write'], budget: sc.budget }],
    ['discovery', { found: sc.tools.map((label, i) => ({ provider: t[i], label, capability: `tool.${t[i]}` })) }],
    ['policy.decision', { outcome: 'permit', reason: 'All requested scopes are inside your delegation.' }],
    spawn('a0', a0),
    spawn('a1', a1, { scopes: ['documents:read'] }),
    call('a0', 0, a0[1][0], 1840),
    call('a1', 1, a1[1][0], 4200),
    spawn('a2', a2),
    spawn('a3', a3, { scopes: ['data:read', 'documents:read'] }),
    msg('a0', 'objective', up(a0[1][1]), true),
    call('a2', 2, a2[1][0], 2600),
    call('a3', 3, a3[1][0], 1500),
    msg('a1', 'a0', up(a1[1][1]), true),
    msg('a0', 'a1', 'That matches what I see on my side.'),
    ['knowledge.shared', { agent: 'a1', note: up(sc.finding) }],
    ['healing.failure_detected', { agent: 'a0', provider: t[0], error_code: '503 service unavailable' }],
    ['agent.spawned', { id: 'heal', label: 'Recovery agent', kind: 'recovery', parent: 'a0', scopes: ['registry:discover'], capabilities: ['failure diagnosis', 'capability search'], budget: 0.5, task: `Find another authorized source to replace ${sc.tools[0]}` }],
    msg('heal', 'a0', `${sc.tools[5]} offers the same capability and is inside the same permission.`),
    ['healing.recovered', { rerouted_to: t[5], attempts: 2 }],
    ['agent.status', { id: 'heal', status: 'sleeping' }],
    call('a0', 5, a0[1][0], 3100),
    msg('a2', 'a3', up(a2[1][1]), true),
    msg('a3', 'a2', up(a3[1][1]), true),
    ['agent.spawned', { id: 'ext', label: 'Outside specialist', kind: 'external', org: 'partner.example', parent: 'a2', scopes: ['receives: summary only'], capabilities: ['second opinion'], budget: 0.8, task: 'Check the conclusion against outside data' }],
    msg('ext', 'a2', 'Checked against outside data. Nothing changes the conclusion.', true),
    ['agent.status', { id: 'ext', status: 'done' }],
    spawn('a4', a4, { kind: 'verifier', scopes: ['data:read', 'documents:read'] }),
    msg('a0', 'a4', 'Queries and working attached.'),
    msg('a1', 'a4', 'Source documents attached.'),
    call('a4', 5, a4[1][1], 2800),
    call('a4', 2, a4[1][1], 2100),
    ['approval.requested', { approval_id: 'demo-approval', action: 'Share the draft with your team', resource: '#team-channel' }],
    ['approval.decided', { approval_id: 'demo-approval', status: 'approved' }],
    msg('a4', 'objective', up(sc.verified.replace(/^[^:]+: /, '')), true),
    ['learning.skill_promoted', { name: sc.skill.replace(/ v\d+$/, ''), version: 1 }],
    ['agent.status', { id: 'a2', status: 'done' }],
    ['agent.status', { id: 'a3', status: 'done' }],
    ['result.delivered', { summary: sc.report.title }],
    ['objective.completed', { summary: sc.report.title }],
  ];
  return script.map(([kind, payload], i) => ({ seq: i + 1, kind, payload }));
}

/** How each agent's results fared when the coordinator checked them, most checked first, and the results sent back, newest first. */
export function checks(events: FleetEvent[]) {
  const verdicts = events.filter((e) => e.kind === 'agent.task_verified' || e.kind === 'agent.task_rejected').map((e) => {
    const p = (e.payload ?? {}) as { worker?: string; task?: string; result?: string };
    return { passed: e.kind === 'agent.task_verified', agent: String(p.worker ?? '').split('/').pop() || 'unknown', task: String(p.task ?? ''), result: String(p.result ?? ''), objective: e.workspace_id, at: e.created_at };
  });
  const agents = new Map<string, { agent: string; passed: number; rejected: number }>();
  for (const v of verdicts) {
    const a = agents.get(v.agent) ?? { agent: v.agent, passed: 0, rejected: 0 };
    a[v.passed ? 'passed' : 'rejected']++;
    agents.set(v.agent, a);
  }
  return { total: verdicts.length, passed: verdicts.filter((v) => v.passed).length, agents: [...agents.values()].sort((a, b) => b.passed + b.rejected - (a.passed + a.rejected)), rejected: verdicts.filter((v) => !v.passed).reverse() };
}
