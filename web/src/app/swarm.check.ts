// Self-check for the event reducer. Run: npm run check
// Fixture mirrors what mycel-server emits for an objective with an injected failure.
import assert from 'node:assert/strict';
import { approvalAsk, approvalTitle, buildSwarm, describe } from './swarm.ts';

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
assert.equal(approvalTitle('payment.execute'), 'Allow payment.execute');
assert.equal(approvalAsk({ action: 'Share the draft', resource: '#team' }), null);
console.log('swarm reducer: ok');
