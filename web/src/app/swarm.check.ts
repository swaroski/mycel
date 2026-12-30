// Self-check for the event reducer. Run: npm run check
// Fixture mirrors what mycel-server emits for an objective with an injected failure.
import assert from 'node:assert/strict';
import { parseCsv } from './csv.ts';
import { csv, metricText, title } from './solve.ts';
import { approvalAsk, approvalTitle, buildSwarm, checks, describe } from './swarm.ts';
import { matches, readTable } from './match.ts';

const A = 'spiffe://mycel.workspace/agents/';
const ev = (seq: number, kind: string, payload: unknown) => ({ seq, kind, payload, created_at: '2026-12-21T00:00:00Z' });
const events = [
  ev(1, 'objective.received', { objective: 'Summarize incidents' }),
  ev(2, 'discovery', { found: [{ capability: 'tool.shell_exec', id: 'executor-primary', provider: A + 'executor-primary' }, { capability: 'tool.shell_exec', id: 'executor-backup', provider: A + 'executor-backup' }] }),
  ev(3, 'policy.decision', { agent: A + 'worker-1', action: 'tool.shell_exec', outcome: 'REQUIRE_APPROVAL', reason: 'approval_required' }),
  ev(4, 'agent.spawned', { id: A + 'coordinator-1', role: 'coordinator', label: 'Coordinator 1', parent: null }),
  ev(5, 'agent.spawned', { id: A + 'worker-1', role: 'worker', label: 'Worker 1', parent: A + 'coordinator-1' }),
  ev(6, 'healing.failure_detected', { agent: A + 'worker-1', provider: A + 'executor-primary', error_code: '503' }),
  ev(7, 'healing.recovered', { agent: A + 'worker-1', rerouted_to: A + 'executor-backup' }),
  ev(8, 'tool.executed', { agent: A + 'worker-1', command: 'echo hi', output: 'hi', provider: A + 'executor-backup' }),
  ev(9, 'objective.completed', {}),
];

const s = buildSwarm(events);
const kinds = (k: string) => s.nodes.filter((n) => n.kind === k).length;
assert.equal(kinds('agent'), 2, 'two agents spawned');
assert.equal(kinds('tool'), 2, 'two discovered tools');
assert.equal(s.lastSeq, 9);
assert.equal(new Set(s.nodes.map((n) => n.id)).size, s.nodes.length, 'node ids are unique');
const ids = new Set(s.nodes.map((n) => n.id));
for (const e of s.edges) assert.ok(ids.has(e.a) && ids.has(e.b), `edge ${e.a} -> ${e.b} points at known nodes`);

// Replaying a prefix must never show nodes from later events.
assert.equal(buildSwarm(events.slice(0, 4)).nodes.filter((n) => n.kind === 'agent').length, 1);
// Unknown and malformed events are ignored, not thrown on.
assert.doesNotThrow(() => buildSwarm([ev(1, 'something.new', null), ev(2, 'agent.spawned', 'not an object')]));

const labels = new Map(s.nodes.map((n) => [n.id, n.label]));
assert.equal(describe(events[5], labels).tone, 'fail');
assert.match(describe(events[2], labels).text, /require approval/);
assert.match(describe(events[2], labels).text, /for Worker 1/);

// A worker hangs off the coordinator that delegated to it, and its plan and calls are its own.
const worker = s.nodes.find((n) => n.id === A + 'worker-1')!;
assert.equal(worker.parent, A + 'coordinator-1');
assert.equal(worker.calls.at(-1)?.what, 'echo hi');
const planned = buildSwarm([...events.slice(0, 5), ev(6, 'model.plan', { agent: A + 'worker-1', command: 'ls' })]);
assert.deepEqual(planned.nodes.find((n) => n.id === A + 'worker-1')!.tasks, ['Plan: ls']);
const verified = buildSwarm([...events.slice(0, 5), ev(6, 'agent.task_verified', { verifier: A + 'coordinator-1', worker: A + 'worker-1', result: '3 files' })]);
assert.deepEqual(verified.nodes.find((n) => n.id === A + 'worker-1')!.findings, ['3 files'], 'a verified result is shown on the agent that produced it');
assert.equal(describe(ev(1, 'agent.task_rejected', { verifier: A + 'coordinator-1', worker: A + 'worker-1' }), labels).tone, 'fail');

// An approval names the exact command, or the page for a web read.
assert.deepEqual(approvalAsk({ action: 'web.fetch', command: 'fetch https://a.example/', resource: 'https://a.example/' }), { what: 'read this web page', detail: 'https://a.example/' });
assert.equal(approvalAsk({ action: 'tool.shell_exec', command: 'ls' })?.detail, 'ls');
assert.equal(approvalAsk({ action: 'mail.send', command: 'mail dana@example.com | Tuesday | Works for me.\\nSee you then.' })?.detail, 'To: dana@example.com\nSubject: Tuesday\n\nWorks for me.\nSee you then.');
assert.equal(approvalTitle('mail.send'), 'Send an email');
assert.equal(approvalTitle('skill.promote'), 'Keep a fix');
assert.equal(approvalAsk({ action: 'skill.promote', command: 'Send commands to executor-backup.', resource: 'skill://reroute' })?.what, 'keep this fix for later objectives');
assert.equal(describe({ seq: 1, kind: 'operator.paused', payload: {} }, new Map()).tone, 'ask');
assert.deepEqual(approvalAsk({ action: 'web.download', command: 'download https://a.example/x.zip | x.zip', resource: 'https://a.example/x.zip' }), { what: 'save this file from the web into its directory', detail: 'https://a.example/x.zip' });
assert.deepEqual(approvalAsk({ action: 'integration.call', command: 'use github.create_issue | {"title": "a | b"}', resource: 'service://github/create_issue' }), { what: 'call github.create_issue, a tool of a service you connected', detail: '{"title": "a | b"}' });
assert.equal(describe(ev(1, 'model.usage', { tokens: 12345, limit: 500000 }), labels).text, 'Model use for this objective: 12,345 of 500,000 tokens allowed.');
assert.equal(describe(ev(1, 'knowledge.used', { titles: ['Deploys'] }), labels).text, 'Agents were given 1 saved note: Deploys.');
assert.equal(describe(ev(1, 'files.attached', { agent: 'spiffe://mycel.workspace/agents/worker-1', files: ['a.csv', 'b.txt'] }), new Map([['spiffe://mycel.workspace/agents/worker-1', 'Worker 1']])).text, 'Worker 1 was handed a.csv, b.txt.');
assert.equal(approvalTitle('browser.fill_secret'), 'Use a stored secret');
assert.deepEqual(approvalAsk({ action: 'browser.act', command: 'click Sign in' }), { what: 'do this on the page its browser has open', detail: 'click Sign in' });
assert.deepEqual(approvalAsk({ action: 'solver.run', command: 'solve document-audit | {"datasets": {}}' }), { what: 'run the document-audit solver on its files', detail: '{"datasets": {}}' });
assert.equal(approvalTitle('payment.execute'), 'Allow payment.execute');
assert.equal(approvalAsk({ action: 'Share the draft', resource: '#team' }), null);
// The evaluations screen counts the coordinator's verdicts per agent.
{
  const verdict = (kind: string, worker: string, at: string) => ({ seq: 1, kind, payload: { worker: `spiffe://mycel.workspace/agents/${worker}`, task: 't', result: 'r' }, workspace_id: 'ws-1', created_at: at });
  const c = checks([verdict('agent.task_verified', 'worker-1', '1'), verdict('agent.task_rejected', 'worker-2', '2'), verdict('agent.task_verified', 'worker-1', '3'), verdict('agent.task_rejected', 'worker-1', '4'), { ...verdict('tool.executed', 'worker-1', '5') }]);
  assert.deepEqual([c.total, c.passed], [4, 2]);
  assert.deepEqual(c.agents, [{ agent: 'worker-1', passed: 2, rejected: 1 }, { agent: 'worker-2', passed: 0, rejected: 1 }]);
  assert.deepEqual(c.rejected.map((v) => v.at), ['4', '2']);
}

assert.equal(title('order_up_to'), 'Order up to');
assert.deepEqual([metricText('service_level', 0.9683), metricText('coverage', 1), metricText('labor_cost', 25984), metricText('findings', 1), metricText('x', null)], ['96.8%', '100%', '25,984', '1', '–']);
assert.equal(csv([{ a: '=1+1', b: 'x, "y"' }, { a: -5, c: '-3.20' }]), "a,b,c\n'=1+1,\"x, \"\"y\"\"\",\n-5,,-3.20\n");
assert.deepEqual(parseCsv('\uFEFFClient, Number\r\n"Bell, ""Farm""\nCo-op",PA-1\r\n\r\nRosa'), [{ client: 'Bell, "Farm"\nCo-op', number: 'PA-1' }, { client: 'Rosa', number: '' }]);
assert.deepEqual(parseCsv(''), []);
console.log('swarm reducer: ok');
// Files are matched to solvers by the names of their columns.
{
  const role = (columns: string[], required = true, optional_columns: string[] = []) => ({ required, description: columns.length ? '' : 'Any CSV file', columns, optional_columns });
  const solver = (name: string, datasets: Record<string, ReturnType<typeof role>>) => ({ name, summary: name, datasets, missing: null }) as unknown as Parameters<typeof matches>[1][number];
  const all = [solver('cleaner', { table: role([]) }), solver('stock', { sales: role(['date', 'sku', 'quantity']), inventory: role(['sku', 'on_hand', 'unit_cost', 'lead_time_days']) }), solver('roster', { staff: role(['name', 'hourly_cost', 'x', 'y', 'z']) })];
  const sales = readTable('export.csv', '\uFEFFDate;SKU;Quantity\n2027-01-01;a;3\n\n');
  assert.deepEqual(sales, { name: 'export.csv', columns: ['date', 'sku', 'quantity'], rows: 1 });
  assert.deepEqual(readTable('q.csv', '"a, b",On hand\n').columns, ['a,_b', 'on_hand']);
  const inventory = readTable('stock.csv', 'sku,on hand,unit-cost,lead_time_days\n');
  const [first, second] = matches([inventory, sales], all);
  assert.deepEqual([first.solver, first.files, first.lacks], ['stock', { sales: 'export.csv', inventory: 'stock.csv' }, []]);
  assert.equal(second.solver, 'cleaner');
  assert.deepEqual(matches([sales, { ...inventory, columns: ['sku', 'on_hand', 'unit_cost'] }], all).find((m) => m.solver === 'stock')?.lacks, ['inventory: lead_time_days']);
  assert.equal(matches([sales], all).some((m) => m.solver === 'roster'), false);
}
