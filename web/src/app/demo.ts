/**
 * Demonstration data for screens the Rust server does not back yet.
 * Everything exported here is rendered under a visible "Demonstration" label.
 */

export const PROJECTS = [
  { id: 'growth', name: 'Growth', about: 'Traffic, content and competitor work.', objectives: 6, artifacts: 9, knowledge: 14, resources: ['Search Console', 'Analytics', 'CMS'] },
  { id: 'platform', name: 'Platform reliability', about: 'Incidents, error triage and fixes.', objectives: 11, artifacts: 17, knowledge: 23, resources: ['GitHub', 'Sentry', 'CI runner'] },
  { id: 'finance', name: 'Finance operations', about: 'Vendor spend, invoices and audits.', objectives: 4, artifacts: 6, knowledge: 8, resources: ['Ledger API', 'Contract folder'] },
];

export type WorkState = 'In progress' | 'Awaiting input' | 'Scheduled' | 'Completed' | 'Failed';

export interface DemoWork {
  id: string;
  objective: string;
  state: WorkState;
  project: string;
  agents: number;
  progress: number;
  spent: number;
  budget: number;
  elapsed: string;
  decisions: number;
  deliverables: number;
  due?: string;
  sleeping?: boolean;
}

export const WORK: DemoWork[] = [
  { id: 'demo', objective: 'Investigate why our organic traffic declined, identify the causes and develop a recovery plan.', state: 'In progress', project: 'Growth', agents: 7, progress: 0.72, spent: 4.18, budget: 12, elapsed: '11 min', decisions: 0, deliverables: 1 },
  { id: 'demo-outage', objective: "Investigate last night's checkout outage and propose a fix.", state: 'Awaiting input', project: 'Platform reliability', agents: 5, progress: 0.86, spent: 3.42, budget: 10, elapsed: '24 min', decisions: 1, deliverables: 1 },
  { id: 'demo-spend', objective: "Audit last year's vendor spend and find what we are overpaying for.", state: 'In progress', project: 'Finance operations', agents: 5, progress: 0.4, spent: 2.1, budget: 15, elapsed: '6 min', decisions: 0, deliverables: 0 },
  { id: 'demo-prospects', objective: 'Find 40 qualified prospects in logistics software and draft outreach.', state: 'In progress', project: 'Growth', agents: 3, progress: 0.18, spent: 0.6, budget: 8, elapsed: '2 h', decisions: 0, deliverables: 0, sleeping: true },
  { id: 'demo-brief', objective: 'Weekly competitor brief: pricing, releases and reviews.', state: 'Scheduled', project: 'Growth', agents: 0, progress: 0, spent: 0, budget: 3, elapsed: '', decisions: 0, deliverables: 0, due: 'Mon 08:00' },
  { id: 'demo-compliance', objective: 'Check cloud configuration against SOC 2 controls.', state: 'Scheduled', project: 'Platform reliability', agents: 0, progress: 0, spent: 0, budget: 6, elapsed: '', decisions: 0, deliverables: 0, due: 'Thu 02:00' },
  { id: 'demo-market', objective: 'Map the market for warehouse robotics and compare the main vendors.', state: 'Completed', project: 'Growth', agents: 5, progress: 1, spent: 4.71, budget: 12, elapsed: '38 min', decisions: 0, deliverables: 2 },
  { id: 'demo-invoices', objective: 'Audit March invoices for duplicates and wrong tax rates.', state: 'Completed', project: 'Finance operations', agents: 4, progress: 1, spent: 1.9, budget: 5, elapsed: '14 min', decisions: 0, deliverables: 1 },
  { id: 'demo-migration', objective: 'Migrate the billing cron jobs to the new scheduler.', state: 'Failed', project: 'Platform reliability', agents: 4, progress: 0.55, spent: 2.8, budget: 6, elapsed: '19 min', decisions: 0, deliverables: 0 },
];

export interface DemoArtifact {
  id: string;
  title: string;
  kind: 'Report' | 'Spreadsheet' | 'Chart' | 'Code' | 'Presentation' | 'Dashboard' | 'Document';
  from: string;
  updated: string;
  versions: { v: number; when: string; by: string; note: string }[];
  sources: { claim: string; evidence: string; by: string }[];
}

export const ARTIFACTS: DemoArtifact[] = [
  {
    id: 'traffic-plan', title: 'Organic traffic recovery plan', kind: 'Report', from: 'Traffic decline investigation', updated: '12 min ago',
    versions: [
      { v: 3, when: '12 min ago', by: 'Independent verifier', note: 'Removed the backlink hypothesis after it failed reproduction.' },
      { v: 2, when: '19 min ago', by: 'Content analyst', note: 'Added the ranked refresh order.' },
      { v: 1, when: '26 min ago', by: 'Analytics investigator', note: 'First draft with timeline and affected pages.' },
    ],
    sources: [
      { claim: '312 product pages lost their canonical tag on 2 March.', evidence: 'Crawl diff, 1 March against 4 March', by: 'Technical auditor' },
      { claim: 'Those pages account for most of the lost sessions.', evidence: 'Warehouse export, sessions by landing page', by: 'Analytics investigator' },
      { claim: 'Two competitors now hold 9 queries.', evidence: 'SERP rank history, 40 tracked queries', by: 'Competitive researcher' },
    ],
  },
  { id: 'lost-pages', title: 'Affected pages and lost sessions', kind: 'Spreadsheet', from: 'Traffic decline investigation', updated: '14 min ago', versions: [{ v: 1, when: '14 min ago', by: 'Analytics investigator', note: 'Exported from the warehouse.' }], sources: [{ claim: '312 rows, one per affected URL.', evidence: 'Warehouse export', by: 'Analytics investigator' }] },
  { id: 'sessions-chart', title: 'Organic sessions, 16 weeks', kind: 'Chart', from: 'Traffic decline investigation', updated: '21 min ago', versions: [{ v: 1, when: '21 min ago', by: 'Analytics investigator', note: 'Weekly series.' }], sources: [{ claim: 'The decline begins the week of 3 March.', evidence: 'Warehouse export', by: 'Analytics investigator' }] },
  { id: 'pool-patch', title: 'Restore connection pool limit', kind: 'Code', from: 'Checkout outage', updated: '1 h ago', versions: [{ v: 2, when: '1 h ago', by: 'Fix author', note: 'Added the config check.' }, { v: 1, when: '1 h ago', by: 'Fix author', note: 'Patch and regression test.' }], sources: [{ claim: 'The 23:10 deploy cut the pool from 50 to 5.', evidence: 'Deploy diff', by: 'Deploy historian' }] },
  { id: 'robotics', title: 'Warehouse robotics: competitive analysis', kind: 'Presentation', from: 'Market map', updated: 'Yesterday', versions: [{ v: 1, when: 'Yesterday', by: 'Market mapper', note: '14 slides.' }], sources: [{ claim: '23 vendors fall into 4 segments.', evidence: 'Vendor list with sources', by: 'Market mapper' }] },
  { id: 'savings', title: 'Vendor savings workbook', kind: 'Spreadsheet', from: 'Vendor spend audit', updated: '2 days ago', versions: [{ v: 1, when: '2 days ago', by: 'Ledger reader', note: 'Ranked by amount.' }], sources: [{ claim: '214 paid seats were never used.', evidence: 'SSO seat export', by: 'Usage auditor' }] },
];

export const SESSIONS = [41, 42, 40, 43, 42, 44, 43, 31, 27, 26, 25, 26, 25, 27, 26, 28].map((v, i) => ({ week: `W${i + 1}`, sessions: v * 1000 }));

export interface DemoRequest {
  id: string;
  kind: string;
  title: string;
  from: string;
  objective: string;
  what: string;
  why: string;
  evidence: string[];
  consequences: string;
  alternatives: string[];
  age: string;
}

export const REQUESTS: DemoRequest[] = [
  { id: 'r-repair', kind: 'Proposed software repair', title: 'Add retry with backoff to the Analytics API connector', from: 'Repair agent', objective: 'Traffic decline investigation', what: 'Merge a 14-line change to the Analytics API connector so that a 503 is retried three times before the connector reports failure.', why: 'The connector failed on a single 503 this morning. The task recovered through the warehouse export, but the connector will fail the same way again.', evidence: ['Failure trace from the run at 09:14', 'Validation: 40 replayed calls, 3 injected 503s, all recovered', 'Diff of connector/analytics.rs'], consequences: 'Future runs wait up to 7 seconds on a failing call before rerouting. No permissions change.', alternatives: ['Keep the connector as it is and rely on rerouting', 'Mark the Analytics API as degraded and prefer the warehouse export'], age: '6 min' },
  { id: 'r-plan', kind: 'Execution plan', title: 'Plan for the vendor spend audit', from: 'Ledger reader', objective: 'Vendor spend audit', what: 'Approve a four-agent plan that reads 12 months of ledger data and 61 contracts.', why: 'You set this objective to Collaborate, so plans wait for you before agents start spending.', evidence: ['Proposed plan, 4 agents, 9 tasks', 'Estimated cost $5.00 to $6.50 of your $15.00 budget'], consequences: 'Agents begin reading the ledger and contract folder with read-only access.', alternatives: ['Limit the audit to the top 20 vendors', 'Skip contract reading and compare spend only'], age: '18 min' },
  { id: 'r-share', kind: 'External data sharing', title: 'Send 9 search queries to linkgraph.example', from: 'Competitive researcher', objective: 'Traffic decline investigation', what: 'Share the 9 queries where rankings were lost with an external backlink agent.', why: 'No connected tool has backlink data. This external agent advertises it and its identity is verified.', evidence: ['The 9 queries, no customer data', 'Agent card and signature for linkgraph.example'], consequences: 'The queries leave your organization. The external agent receives nothing else and cannot call your tools.', alternatives: ['Skip the backlink check', 'Connect a backlink data provider of your own'], age: '31 min' },
  { id: 'r-skill', kind: 'Learned improvement', title: 'Promote "analytics-source-fallback" to a shared skill', from: 'Learning service', objective: 'Organization knowledge', what: 'Let every agent in the Growth project reuse this recovery procedure.', why: 'It worked in this run and passed validation on 12 replayed failures.', evidence: ['Validation run: 12 of 12 recovered', 'Procedure, 3 steps'], consequences: 'Agents that lose the Analytics API go to the warehouse export first, without searching.', alternatives: ['Keep it private to this objective', 'Reject and delete the candidate'], age: '1 h' },
  { id: 'r-perm', kind: 'Additional permission', title: 'Grant cms:write to the Technical auditor', from: 'Technical auditor', objective: 'Traffic decline investigation', what: 'Allow one agent to edit page templates in the CMS for the rest of this objective.', why: 'Restoring the canonical tag needs a template edit. The agent holds cms:read only.', evidence: ['Template diff it intends to apply', 'List of the 312 affected pages'], consequences: 'The agent can change templates until the objective ends. The grant is recorded and expires with the task.', alternatives: ['Apply the template change yourself from the diff', 'Grant write access to a single template'], age: '2 h' },
];

export type KState = 'verified' | 'unvalidated' | 'candidate' | 'accepted' | 'rejected' | 'rolled back';

export const KNOWLEDGE: { section: string; items: { id: string; title: string; body: string; state: KState; source: string; used: number }[] }[] = [
  { section: 'Experiences', items: [
    { id: 'e1', title: 'Traffic decline traced to a template change', body: 'A canonical tag removed from a product template explained most of a sudden organic decline.', state: 'verified', source: 'Traffic decline investigation', used: 2 },
    { id: 'e2', title: 'Checkout outage caused by pool size', body: 'A deploy reduced the connection pool from 50 to 5.', state: 'verified', source: 'Checkout outage', used: 1 },
    { id: 'e3', title: 'Leasing may be displacing purchase in robotics', body: 'Seen on 5 vendor pricing pages. Not confirmed by filings.', state: 'unvalidated', source: 'Market map', used: 0 },
  ] },
  { section: 'Learned skills', items: [
    { id: 's1', title: 'analytics-source-fallback v1', body: 'When the Analytics API fails, query the warehouse export with the same segment definition.', state: 'verified', source: 'Validated on 12 replayed failures', used: 3 },
    { id: 's2', title: 'crawl-diff-before-after v2', body: 'Compare two crawls around a suspected change date and list tags that disappeared.', state: 'verified', source: 'Validated on 4 objectives', used: 5 },
  ] },
  { section: 'Memory', items: [
    { id: 'm1', title: 'Fiscal year starts 1 February', body: 'Use this when a request says "this year" in a finance context.', state: 'verified', source: 'Told by a user', used: 9 },
    { id: 'm2', title: 'The web team prefers pull requests under 200 lines', body: 'Observed from review comments on three pull requests.', state: 'unvalidated', source: 'Agent observation', used: 1 },
  ] },
  { section: 'Recovery procedures', items: [
    { id: 'p1', title: 'Search Console quota exceeded', body: 'Wait for the daily reset, or reduce the date range and page through results.', state: 'verified', source: 'Validated on 6 replayed failures', used: 2 },
  ] },
  { section: 'Organizational knowledge', items: [
    { id: 'o1', title: 'Deploy freeze: Fridays after 15:00', body: 'Agents propose changes but do not merge during the freeze.', state: 'verified', source: 'Platform handbook', used: 4 },
  ] },
];

export const IMPROVEMENTS: { id: string; when: string; title: string; kind: 'Skill' | 'Harness' | 'Routing'; state: KState; result: string; version: string }[] = [
  { id: 'i6', when: 'Today', title: 'Promote analytics-source-fallback to the Growth project', kind: 'Skill', state: 'candidate', result: '12 of 12 replayed failures recovered', version: 'h14 candidate' },
  { id: 'i5', when: '2 days ago', title: 'Ask the verifier to recompute figures from raw data', kind: 'Harness', state: 'accepted', result: 'Evaluation score 0.81 to 0.88 on 40 tasks', version: 'h13' },
  { id: 'i4', when: '5 days ago', title: 'Route crawl tasks to the faster crawler first', kind: 'Routing', state: 'rolled back', result: 'Faster, but missed JavaScript-rendered pages', version: 'h12 reverted to h11' },
  { id: 'i3', when: '9 days ago', title: 'Shorten planning prompts', kind: 'Harness', state: 'rejected', result: 'Evaluation score 0.81 to 0.74', version: 'not released' },
  { id: 'i2', when: '2 weeks ago', title: 'crawl-diff-before-after v2', kind: 'Skill', state: 'accepted', result: 'Passed on 4 objectives', version: 'h11' },
  { id: 'i1', when: '3 weeks ago', title: 'Give each agent a spending estimate before it starts', kind: 'Harness', state: 'accepted', result: 'Budget overruns on 40 tasks: 6 to 1', version: 'h10' },
];

export const CATEGORIES = ['Applications', 'Databases', 'Developer tools', 'MCP servers', 'REST APIs', 'External agents', 'Model providers', 'Webhooks', 'Custom SDK integrations'] as const;

export interface DemoIntegration {
  id: string;
  name: string;
  category: (typeof CATEGORIES)[number];
  about: string;
  status: 'Connected' | 'Degraded' | 'Not connected';
  auth: string;
  capabilities: string[];
  scopes: string[];
}

export const INTEGRATIONS: DemoIntegration[] = [
  { id: 'github', name: 'GitHub', category: 'Developer tools', about: 'Repositories, branches, pull requests and checks.', status: 'Connected', auth: 'GitHub App, installed on 4 repositories', capabilities: ['repo.read', 'branch.create', 'pull_request.open', 'checks.read'], scopes: ['code:read', 'code:write (branches only)'] },
  { id: 'sentry', name: 'Sentry', category: 'Developer tools', about: 'Error groups, stack traces and releases.', status: 'Connected', auth: 'API token, read only', capabilities: ['issues.list', 'events.read'], scopes: ['errors:read'] },
  { id: 'slack', name: 'Slack', category: 'Applications', about: 'Progress updates and approval requests in channels.', status: 'Connected', auth: 'OAuth, 3 channels', capabilities: ['message.post', 'approval.request'], scopes: ['chat:write (3 channels)'] },
  { id: 'salesforce', name: 'Salesforce', category: 'Applications', about: 'Accounts, opportunities and notes.', status: 'Not connected', auth: 'OAuth', capabilities: ['account.read', 'opportunity.read', 'note.write'], scopes: [] },
  { id: 'postgres', name: 'Postgres', category: 'Databases', about: 'Query a database through a scoped role.', status: 'Connected', auth: 'Role mycel_ro, read only', capabilities: ['sql.query'], scopes: ['warehouse:read'] },
  { id: 'warehouse', name: 'Warehouse export', category: 'Databases', about: 'Nightly analytics export.', status: 'Connected', auth: 'Service account', capabilities: ['analytics.query'], scopes: ['analytics:read'] },
  { id: 'analytics', name: 'Analytics API', category: 'REST APIs', about: 'Sessions, landing pages and segments.', status: 'Degraded', auth: 'OAuth', capabilities: ['analytics.query'], scopes: ['analytics:read'] },
  { id: 'search-console', name: 'Search Console', category: 'REST APIs', about: 'Queries, clicks and indexing status.', status: 'Connected', auth: 'OAuth', capabilities: ['search.performance', 'index.status'], scopes: ['search-console:read'] },
  { id: 'fs-mcp', name: 'Filesystem MCP server', category: 'MCP servers', about: 'Read and write files in a sandboxed directory.', status: 'Connected', auth: 'Local process, no credentials', capabilities: ['file.read', 'file.write', 'file.search'], scopes: ['files:workspace'] },
  { id: 'browser-mcp', name: 'Browser MCP server', category: 'MCP servers', about: 'Fetch and read public web pages.', status: 'Connected', auth: 'None', capabilities: ['web.fetch', 'web.search'], scopes: ['web:read'] },
  { id: 'linkgraph', name: 'linkgraph.example', category: 'External agents', about: 'An outside A2A agent that reports backlink profiles.', status: 'Connected', auth: 'Verified agent card, trust level: limited', capabilities: ['backlinks.profile'], scopes: ['receives: queries only'] },
  { id: 'anthropic', name: 'Anthropic', category: 'Model providers', about: 'Claude models for planning and execution.', status: 'Not connected', auth: 'API key', capabilities: ['model.generate'], scopes: [] },
  { id: 'deploy-hook', name: 'Deploy finished', category: 'Webhooks', about: 'Starts a smoke-test objective after each deploy.', status: 'Connected', auth: 'Signed payloads (HMAC)', capabilities: ['trigger.objective'], scopes: ['starts: Platform reliability'] },
  { id: 'billing-sdk', name: 'Billing service', category: 'Custom SDK integrations', about: 'Your internal billing system, wrapped with the Rust SDK.', status: 'Connected', auth: 'mTLS', capabilities: ['invoice.read', 'invoice.flag'], scopes: ['billing:read', 'billing:flag'] },
];

const days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
export const OPS = {
  daily: days.map((d, i) => ({
    day: d,
    completed: [14, 18, 16, 21, 19, 6, 5][i],
    failed: [1, 2, 0, 1, 1, 0, 0][i],
    recovered: [3, 4, 2, 5, 3, 1, 0][i],
    cost: [38.2, 46.9, 41.3, 55.0, 49.6, 12.1, 9.8][i],
    minutes: [17, 16, 15, 14, 14, 12, 13][i],
  })),
  models: [
    { model: 'claude-opus', tokens: 18.4, cost: 141.2 },
    { model: 'claude-sonnet', tokens: 52.7, cost: 96.8 },
    { model: 'claude-haiku', tokens: 61.0, cost: 14.9 },
  ],
  security: [
    { when: 'Today 09:14', what: 'Permission denied: cms:write requested by Technical auditor', outcome: 'Escalated to inbox' },
    { when: 'Yesterday 17:40', what: 'External agent linkgraph.example presented a valid identity', outcome: 'Admitted, limited trust' },
    { when: 'Tue 02:11', what: 'Budget ceiling reached on "Billing cron migration"', outcome: 'Swarm paused' },
  ],
};

export const SUGGESTED = [
  'Investigate new production errors from the last 24 hours and propose fixes.',
  "Compare our three largest suppliers' contracts and show where we can save.",
  'Find 30 qualified prospects in logistics software and draft outreach.',
  "Summarize what changed on our competitors' pricing pages this week.",
];

export const POLICIES = [
  { id: 'p-default', name: 'Default delegation', rule: 'Agents receive a subset of the requesting user\'s scopes, never more.', applies: 'All objectives' },
  { id: 'p-write', name: 'Writes need approval', rule: 'Any action with a :write scope outside a sandbox waits for a human.', applies: 'All projects' },
  { id: 'p-external', name: 'External agents are limited', rule: 'Outside agents receive only the data named in an approved sharing request and cannot call tools.', applies: 'Federation' },
  { id: 'p-budget', name: 'Budget ceilings', rule: 'A swarm pauses at 100% of its budget. Only the owner can raise it.', applies: 'All objectives' },
];

export type Trust = 'Blocked' | 'Limited' | 'Trusted';

export const EXTERNAL: { id: string; name: string; org: string; protocol: 'A2A' | 'MCP'; offers: string; identity: string; trust: Trust; receives: string; calls: number; last: string }[] = [
  { id: 'partner', name: 'Outside specialist', org: 'partner.example', protocol: 'A2A', offers: 'A second opinion on a conclusion', identity: 'Agent card signed by partner.example', trust: 'Limited', receives: 'Summaries you approve', calls: 4, last: '11 min ago' },
  { id: 'linkgraph', name: 'Backlink profiler', org: 'linkgraph.example', protocol: 'A2A', offers: 'Backlink profiles for a list of queries', identity: 'Agent card signed by linkgraph.example', trust: 'Limited', receives: 'Search queries you approve', calls: 1, last: 'Yesterday' },
  { id: 'filings', name: 'Filings reader', org: 'openfilings.example', protocol: 'MCP', offers: 'Company filings by ticker', identity: 'Server certificate, no agent card', trust: 'Trusted', receives: 'Ticker symbols', calls: 23, last: '38 min ago' },
  { id: 'reviews', name: 'Review collector', org: 'reviewdata.example', protocol: 'A2A', offers: 'Customer reviews by product', identity: 'Signature did not verify', trust: 'Blocked', receives: 'Nothing', calls: 0, last: 'Never' },
];

/** Authority currently lent to an agent outside the organization. */
export const GRANTS = [
  { id: 'g1', to: 'partner.example', from: 'Log analyst', scope: 'Read the draft summary of the checkout outage', expires: 'When the objective ends' },
  { id: 'g2', to: 'linkgraph.example', from: 'Competitive researcher', scope: '9 search queries, one request', expires: 'After one use' },
  { id: 'g3', to: 'openfilings.example', from: 'Filings reader', scope: 'Look up filings for 23 tickers', expires: 'In 6 days' },
];
