import { ArrowRight, Check } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, Navigate, Route, Routes, useParams } from 'react-router-dom';
import SwarmView from '../app/SwarmGraph';
import { CATEGORIES, INTEGRATIONS, REQUESTS } from '../app/demo';
import { demoEvents } from '../app/swarm';
import { Button, DemoNote } from '../components/ui';
import { Boundaries, EXAMPLES, H2, Packs, Section } from './HomeSections';
import { REPO } from './Layout';
import Scene, { SCENARIOS } from './Scene';
import { SolversPage } from './Solvers';

function useTitle(title: string) {
  useEffect(() => {
    document.title = `${title} · Mycel`;
  }, [title]);
}

function Head({ title, children, cta }: { title: React.ReactNode; children: React.ReactNode; cta?: React.ReactNode }) {
  return (
    <header className="mx-auto max-w-[1360px] px-5 pt-16 pb-12 sm:px-8 sm:pt-24">
      <h1 className="display max-w-[18ch] text-[clamp(2.6rem,7vw,5rem)]">{title}</h1>
      <p className="mt-6 max-w-[58ch] text-[17px] leading-relaxed text-ink-2">{children}</p>
      {cta && <div className="mt-7 flex flex-wrap gap-2.5">{cta}</div>}
    </header>
  );
}

function Code({ title, children }: { title: string; children: string }) {
  return (
    <figure className="overflow-hidden rounded-[10px] border-2 border-ink bg-[#111014] shadow-lift">
      <figcaption className="border-b-2 border-ink bg-pop px-4 py-1.5 font-mono text-[11px] text-pop-ink">{title}</figcaption>
      <pre className="overflow-x-auto p-4 font-mono text-[12.5px] leading-relaxed text-[#f4f2ec]"><code>{children}</code></pre>
    </figure>
  );
}

const Rows = ({ items }: { items: [string, React.ReactNode][] }) => (
  <dl className="border-t-2 border-ink">
    {items.map(([k, v]) => (
      <div key={k} className="grid gap-x-10 gap-y-1 border-b border-line py-5 md:grid-cols-[18rem_1fr]">
        <dt className="serif text-[21px] leading-tight">{k}</dt>
        <dd className="max-w-[62ch] text-[15px] text-ink-2">{v}</dd>
      </div>
    ))}
  </dl>
);

const Band = ({ children, theme = 'brand' }: { children: React.ReactNode; theme?: 'brand' | 'light' }) => (
  <div data-theme={theme} className={'border-y-2 border-[#111014] ' + (theme === 'brand' ? 'bg-paper' : 'bg-pop')}>{children}</div>
);

const start = <Button to="/app" size="lg">Start working <ArrowRight size={16} /></Button>;

/* ───────────────────────── Product ───────────────────────── */

function Product() {
  useTitle('Product');
  const events = useMemo(() => demoEvents(SCENARIOS[0]), []);
  const r = REQUESTS[0];
  return (
    <>
      <Head title={<>One workspace, from the ask to the <em>answer.</em></>} cta={start}>
        You describe an outcome. Mycel plans it, assembles the agents, shows you the work as it happens, asks when a
        decision is yours, and hands back something you can use.
      </Head>
      <Section className="!pt-4">
        <div className="grid gap-10 lg:grid-cols-12">
          <div className="lg:col-span-4">
            <p className="num font-mono text-[12px] text-brand">1 of 4</p>
            <H2 className="!text-[2.6rem]">Say what you want done.</H2>
            <p className="mt-4 text-[15.5px] text-ink-2">The composer takes a plain objective, any files, the connections it may use, a budget and how much say you want. Four modes set the level of autonomy.</p>
          </div>
          <div className="overflow-hidden rounded-[10px] border-2 border-ink bg-surface shadow-lift lg:col-span-8">
            <p className="serif p-5 text-[22px] leading-snug">Investigate last night's checkout outage and propose a fix.</p>
            <div className="flex flex-wrap items-center gap-2 border-t-2 border-ink bg-paper px-4 py-2.5 text-[13px]">
              {['Assist', 'Collaborate', 'Autonomous', 'Recurring'].map((m) => <span key={m} className={'rounded-[5px] border-[1.5px] border-ink px-2.5 py-1 font-medium ' + (m === 'Collaborate' ? 'bg-brand text-brand-ink' : 'bg-surface')}>{m}</span>)}
              <span className="ml-2 text-muted">Budget $10 · GitHub, Sentry</span>
            </div>
            <p className="border-t border-line px-5 py-2.5 text-[13px] text-muted"><b className="text-ink">Collaborate.</b> You approve the plan. Agents then work, and stop before anything sensitive.</p>
          </div>
        </div>
      </Section>
      <Band>
        <Section>
          <p className="num font-mono text-[12px] text-brand">2 of 4</p>
          <H2>Watch the swarm work.</H2>
          <p className="mt-4 max-w-[58ch] text-[15.5px] text-ink-2">This is the swarm view from the application, running a recorded example. Switch layouts, drag to pan, select an agent to see its tasks, permissions and tool calls, or replay from the first event.</p>
          <div data-theme="light" className="mt-8 h-[36rem] overflow-hidden rounded-[10px] border-2 border-ink bg-paper shadow-lift">
            <SwarmView events={events} live={false} className="h-full" />
          </div>
          <DemoNote className="mt-3 !border-white/50 !text-white">Recorded example, not live activity</DemoNote>
        </Section>
      </Band>
      <Section>
        <div className="grid gap-10 lg:grid-cols-12">
          <div className="lg:col-span-4 lg:order-2">
            <p className="num font-mono text-[12px] text-brand">3 of 4</p>
            <H2 className="!text-[2.6rem]">Decide what is yours to decide.</H2>
            <p className="mt-4 text-[15.5px] text-ink-2">Requests arrive in one inbox. Each says what is asked, why, what the evidence is and what happens if you agree, so you can answer without reading a trace.</p>
          </div>
          <article className="rounded-[10px] border-2 border-ink bg-surface p-5 shadow-lift lg:col-span-8">
            <p className="text-[12.5px] text-muted">{r.kind} · from {r.from}</p>
            <h3 className="serif mt-1 text-[24px] leading-tight">{r.title}</h3>
            <dl className="mt-4 grid gap-y-3 text-[14px] sm:grid-cols-[9rem_1fr]">
              <dt className="text-muted">What</dt><dd>{r.what}</dd>
              <dt className="text-muted">Why</dt><dd>{r.why}</dd>
              <dt className="text-muted">If you approve</dt><dd>{r.consequences}</dd>
            </dl>
            <div className="mt-5 flex gap-2"><span className="rounded-[6px] border-[1.5px] border-ink bg-brand px-4 py-2 text-[13.5px] font-semibold text-brand-ink">Approve</span><span className="rounded-[6px] border-[1.5px] border-ink px-4 py-2 text-[13.5px] font-semibold">Reject</span><span className="rounded-[6px] border-[1.5px] border-ink px-4 py-2 text-[13.5px] font-semibold">Request changes</span></div>
          </article>
        </div>
      </Section>
      <Band theme="light">
        <Section>
          <div className="grid items-center gap-10 text-pop-ink lg:grid-cols-12">
            <div className="lg:col-span-5">
              <p className="num font-mono text-[12px]">4 of 4</p>
              <H2>Get something you can use.</H2>
              <p className="mt-4 text-[15.5px]">Reports, spreadsheets, charts, code and slides open in Artifact Studio with their sources and version history. Keep talking to the agents while the artifact is open.</p>
            </div>
            <div className="relative h-[26rem] lg:col-span-7"><Scene t={6.99} sc={SCENARIOS[0]} motion={false} quiet /></div>
          </div>
        </Section>
      </Band>
      <Boundaries />
    </>
  );
}

/* ───────────────────────── Solutions ───────────────────────── */

const SOLUTIONS: Record<string, { name: string; title: React.ReactNode; lead: string; scenario: number; jobs: string[]; connects: string[]; care: [string, string][] }> = {
  'software-engineering': {
    name: 'Software engineering', scenario: 0,
    title: <>From error report to <em>reviewed pull request.</em></>,
    lead: 'Connect your repository and your error tracker. Mycel investigates what broke, writes the fix in a sandbox, runs the tests and asks before it opens a pull request.',
    jobs: ['Investigate a production outage and propose a fix.', 'Triage new errors every morning and group them by cause.', 'Build a feature from a written spec, with tests.', 'Upgrade a dependency and repair what it breaks.'],
    connects: ['GitHub', 'Sentry', 'CI runner', 'Sandboxed shell', 'Slack'],
    care: [['Code runs in isolation', 'Agents work on a branch inside a sandbox. Your main branch changes only through a pull request you approve.'], ['A second agent reviews', 'The agent that wrote a fix does not verify it. An independent reviewer reruns the tests.'], ['Failures do not stall the run', 'If the CI provider is down, agents look for another permitted runner and continue.']],
  },
  research: {
    name: 'Research', scenario: 2,
    title: <>Research where every number has <em>a source.</em></>,
    lead: 'Give Mycel a question about a market, a technology or a body of documents. Specialists read in parallel, compare notes, and a fact checker traces each figure back to where it came from.',
    jobs: ['Map a market and compare the main vendors.', 'Summarize what 200 customer interviews say about pricing.', 'Review the literature on a method and list open questions.', 'Compare three regulatory regimes for a new product.'],
    connects: ['Web search', 'Filings', 'Document folders', 'Your CRM notes'],
    care: [['Claims link to evidence', 'The report keeps a source for each claim. Open one to see the page or passage behind it.'], ['Unverified stays marked', 'An observation that no second agent could reproduce is labelled as unvalidated and is never reused silently.'], ['You steer mid-run', 'Tell the swarm to focus on one region or dig into one hypothesis while it works.']],
  },
  'business-operations': {
    name: 'Business operations', scenario: 1,
    title: <>The audits nobody has <em>time for.</em></>,
    lead: 'Vendor spend, contract terms, invoices, unused licences, failing internal services. Mycel reads across the systems where that information lives and comes back with findings ranked by what they are worth.',
    jobs: ['Audit vendor spend and find what we are overpaying for.', 'Compare suppliers and read the contract terms.', 'Check incoming invoices against agreed rates.', 'Detect a failing service and carry out an approved fix.'],
    connects: ['ERP and ledger', 'Contract folder', 'Identity provider', 'Monitoring', 'Slack'],
    care: [['Read-only by default', 'Agents read the ledger and the contracts. Anything that writes or pays waits for a person.'], ['Savings are recomputed', 'A separate verifier recalculates every figure from the raw rows before it reaches you.'], ['Runs on a schedule', 'Turn a one-off audit into an automation with a cost limit per run.']],
  },
  marketing: {
    name: 'Marketing', scenario: 4,
    title: <>Campaigns, from the research to <em>the finished video.</em></>,
    lead: 'Mycel researches competitors, develops campaign concepts, writes scripts, generates images, video and voiceover through the models you connect, publishes what you approve and reports how it performed. No video production workflow has to be built first.',
    jobs: ['Research competitors, develop a campaign and produce the videos for it.', 'Investigate why organic traffic declined and plan the recovery.', "Track competitors' pricing, releases and reviews.", 'Find qualified prospects and draft personal outreach.', 'Audit 200 articles and rank which to refresh first.'],
    connects: ['Video and image models', 'Meta Ads', 'Search Console', 'Analytics', 'CMS', 'Salesforce'],
    care: [['Causes are verified', 'An independent agent reproduces each cause from raw data before it goes in the plan.'], ['Nothing is published for you', 'Videos, ads and outreach are prepared for your review. Publishing and spending need a permission you grant on purpose.'], ['It measures the result', 'A follow-up automation tracks the same pages for weeks after a fix.']],
  },
  'financial-research': {
    name: 'Financial research', scenario: 3,
    title: <>Test the idea before any <em>money moves.</em></>,
    lead: 'Mycel monitors the markets you name, assembles specialists when a setup appears, backtests the idea against your risk limits and trades it on paper. Real orders are outside what agents can do unless you grant it.',
    jobs: ['Evaluate a strategy and test it in paper trading.', 'Monitor a watchlist and report what changed each morning.', 'Read new filings and flag changes in guidance.', 'Check a portfolio against risk limits every day.'],
    connects: ['Market data API', 'Backtest engine', 'Paper trading account', 'News feed'],
    care: [['Paper trading unless you say otherwise', 'Placing a real order is its own permission, and you have to grant it on purpose. Without it, agents can only use a paper account.'], ['Risk limits are policy', 'Your limits are written as policy rules that the engine checks. No model decides whether a limit applies.'], ['Results are rerun', 'A verifier reruns each backtest before the review reaches you.']],
  },
};

function SolutionIndex() {
  useTitle('Solutions');
  return (
    <>
      <Head title={<>Built for more than <em>one kind of work.</em></>} cta={start}>
        Mycel has no fixed set of agents. The same workspace takes on engineering, research, operations, marketing
        and financial work, because the team is assembled for each objective.
      </Head>
      <Section className="!pt-4">
        <ul className="border-t-2 border-ink">
          {Object.entries(SOLUTIONS).map(([slug, s]) => (
            <li key={slug}>
              <Link to={slug} className="group grid items-baseline gap-x-10 gap-y-1 border-b border-line py-6 transition-[background-color,padding] duration-300 ease-out-expo hover:bg-brand hover:px-5 hover:text-brand-ink md:grid-cols-[20rem_1fr_auto]">
                <span className="serif text-[28px] leading-tight">{s.name}</span>
                <span className="text-[15px] text-ink-2 group-hover:text-brand-ink">{s.jobs[0]}</span>
                <ArrowRight size={18} />
              </Link>
            </li>
          ))}
        </ul>
      </Section>
      <div className="border-y-2 border-ink bg-surface"><Packs /></div>
      <Section>
        <h2 className="serif text-[26px]">Jobs teams hand it</h2>
        <ul className="mt-4 grid gap-x-10 border-t-2 border-ink md:grid-cols-2">
          {EXAMPLES.map((e) => (
            <li key={e.field} className="border-b border-line py-4"><span className="font-semibold">{e.field}.</span> <span className="text-ink-2">{e.objective}</span></li>
          ))}
        </ul>
      </Section>
    </>
  );
}

function Solution() {
  const { slug = '' } = useParams();
  const s = SOLUTIONS[slug];
  useTitle(s?.name ?? 'Solutions');
  if (!s) return <Navigate to="/solutions" replace />;
  const sc = SCENARIOS[s.scenario];
  return (
    <>
      <Head title={s.title} cta={<>{start}<Button to="/solutions" variant="quiet" size="lg">All solutions</Button></>}>{s.lead}</Head>
      <Band>
        <div className="mx-auto grid max-w-[1360px] gap-8 px-5 py-14 sm:px-8 lg:grid-cols-12">
          <div className="lg:col-span-4">
            <p className="text-[13px] text-muted">An example objective</p>
            <p className="serif mt-2 text-[26px] leading-snug">{sc.objective}</p>
            <ul className="mt-6 space-y-2 text-[14.5px] text-ink-2">
              {sc.agents.map(([name, lines]) => <li key={name}><b className="text-ink">{name}:</b> {lines[1]}.</li>)}
            </ul>
          </div>
          <div className="relative h-[30rem] lg:col-span-8"><Scene t={5.9} sc={sc} motion={false} /></div>
        </div>
      </Band>
      <Section>
        <div className="grid gap-x-10 gap-y-12 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <H2 className="!text-[2.6rem]">What you can hand it</H2>
            <ul className="mt-6 border-t-2 border-ink">{s.jobs.map((j) => <li key={j} className="serif border-b border-line py-3.5 text-[19px] leading-snug">{j}</li>)}</ul>
            <p className="mt-6 text-[13px] text-muted">Works with</p>
            <ul className="mt-2 flex flex-wrap gap-1.5">{s.connects.map((c) => <li key={c} className="rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 py-1 text-[13px] font-medium">{c}</li>)}</ul>
          </div>
          <div className="lg:col-span-7"><Rows items={s.care} /></div>
        </div>
      </Section>
    </>
  );
}

/* ───────────────────────── Developers ───────────────────────── */

const DEV_TABS: [string, string, string, string][] = [
  ['REST API', 'Start an objective and stream its events', `# start an objective
curl -X POST http://127.0.0.1:4000/api/objectives \\
  -H 'content-type: application/json' \\
  -d '{"objective": "Summarize open incidents", "require_approval": true}'
# => {"id": "01a29af7-..."}

# follow it as server-sent events
curl -N http://127.0.0.1:4000/api/objectives/01a29af7-.../events
# event: agent.spawned
# event: healing.recovered
# event: result.delivered`, 'The server exposes objectives, events, approvals, automations, knowledge, skills, memory, the capability registry, fleet limits and the audit trail under /api.'],
  ['Policy', 'Declare what agents may do', `apiVersion: mycel.dev/v1alpha1
kind: Policy
id: abc-supplier-v1
subjects:
  - organization: xyz.com
rules:
  - { id: read-inventory, action: inventory.read, resource: "supplier://abc/*", effect: allow }
  - { action: quote.create, effect: allow, conditions: { max_value: 100000 } }
  - { action: quote.create, effect: approval, conditions: { value_above: 100000 } }
  - { action: payment.execute, effect: deny }
delegation:
  allowed: [inventory.read, pricing.read]
  forbidden: [payment.execute]
  max_depth: 2`, 'Policies are declarative YAML. Evaluation is deterministic and no model takes part in it.'],
  ['Rust SDK', 'Evaluate a request in your own service', `use mycel_policy::PolicySet;

let policy = PolicySet::from_yaml(&std::fs::read_to_string("policy.yaml")?)?;
let result = policy.evaluate(&request); // ALLOW / DENY / REQUIRE_APPROVAL + reason code`, 'Each capability is a crate you can use alone: mycel-grant, mycel-policy, mycel-audit, mycel-swarm, mycel-registry and the rest.'],
  ['Deploy', 'Run the server', `git clone https://github.com/swaroski/mycel
cd mycel && cargo test --workspace

# build the web app, then start the server
(cd web && npm install && npm run build)
ANTHROPIC_API_KEY=...  \\
MYCEL_ADDR=127.0.0.1:4000 \\
MYCEL_DB=mycel.db \\
MYCEL_WEB_DIR=web/dist \\
  cargo run -p mycel-server`, 'One binary and a SQLite file. Without an API key the server uses an echo provider, so you can try everything offline.'],
];

const CRATES: [string, string][] = [
  ['mycel-core', 'SPIFFE-style identity, capability and resource pattern matching'],
  ['mycel-grant', 'Signed delegation grants (EdDSA), attenuation, chain verification, trust store'],
  ['mycel-policy', 'Identity, capability, resource and chain resolve to allow, deny or require approval'],
  ['mycel-audit', 'Hash-chained, tamper-evident audit log with per-tenant read scoping'],
  ['mycel-swarm', 'Agent lifecycle state machine, durable task state, budget-bounded spawning'],
  ['mycel-registry', 'Capability discovery, kept separate from authorization'],
  ['mycel-messaging', 'Mailboxes, broadcast, pub/sub, task claiming, independent peer verification'],
  ['mycel-federation', 'A2A and MCP external discovery and delegation, outbound policy, untrusted results'],
  ['mycel-healing', 'Failure classification, bounded recovery, approval-gated repair pipeline'],
  ['mycel-memory', 'Episodic record log and versioned procedural skills'],
  ['mycel-learning', 'Evaluator-gated promotion of skills, with rollback on regression'],
];

function Developers() {
  useTitle('Developers');
  const [tab, setTab] = useState(0);
  const [, title, code, note] = DEV_TABS[tab];
  return (
    <>
      <Head title={<>Infrastructure for agent swarms, in <em>eleven crates.</em></>} cta={<><Button href={REPO} size="lg">Open the repository</Button><Button to="/docs" variant="outline" size="lg">Read the docs</Button></>}>
        Mycel is written in Rust and licensed under Apache-2.0. Use the whole server, or take a single crate for
        delegation, policy, audit or recovery and add it to the agent framework you already run.
      </Head>
      <Section className="!pt-4">
        <div className="grid gap-8 lg:grid-cols-[15rem_1fr]">
          <div role="tablist" aria-label="Examples" aria-orientation="vertical" className="flex gap-2 overflow-x-auto lg:flex-col">
            {DEV_TABS.map(([name], i) => (
              <button key={name} role="tab" type="button" aria-selected={i === tab} onClick={() => setTab(i)} className={'shrink-0 rounded-[8px] border-2 border-ink px-4 py-3 text-left text-[15px] font-semibold ' + (i === tab ? 'bg-brand text-brand-ink shadow-[4px_4px_0_var(--ink)]' : 'bg-surface hover:bg-pop hover:text-pop-ink')}>{name}</button>
            ))}
          </div>
          <div role="tabpanel"><Code title={title}>{code}</Code><p className="mt-4 max-w-[64ch] text-[15px] text-ink-2">{note}</p></div>
        </div>
      </Section>
      <Band>
        <Section>
          <div className="grid gap-x-10 gap-y-10 lg:grid-cols-2">
            <div>
              <H2 className="!text-[2.6rem]">MCP and REST tools</H2>
              <p className="mt-4 max-w-[50ch] text-[15.5px] text-ink-2">A tool provider registers its capabilities in the registry. Agents can find it from then on. Finding it authorizes nothing: each call still goes through the policy engine with the caller's delegation chain.</p>
            </div>
            <div>
              <H2 className="!text-[2.6rem]">A2A federation</H2>
              <p className="mt-4 max-w-[50ch] text-[15.5px] text-ink-2">Agents from another organization can be discovered and delegated to. An outbound policy decides what data may leave, and whatever comes back is treated as untrusted until it is verified.</p>
            </div>
          </div>
        </Section>
      </Band>
      <Section>
        <H2 className="!text-[2.6rem]">The crates</H2>
        <dl className="mt-8 border-t-2 border-ink">
          {CRATES.map(([name, what]) => <div key={name} className="grid gap-x-8 border-b border-line py-3.5 sm:grid-cols-[13rem_1fr]"><dt className="font-mono text-[13.5px] font-medium">{name}</dt><dd className="text-[15px] text-ink-2">{what}</dd></div>)}
        </dl>
        <p className="mt-4 text-[13.5px] text-muted">The README reports 117 passing tests across the workspace at the last local run.</p>
      </Section>
    </>
  );
}

/* ───────────────────────── Integrations ───────────────────────── */

function Integrations() {
  useTitle('Integrations');
  const [q, setQ] = useState('');
  const [cat, setCat] = useState('All');
  const list = INTEGRATIONS.filter((i) => (cat === 'All' || i.category === cat) && (i.name + i.about).toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <Head title={<>If it has an interface, Mycel can <em>work with it.</em></>}>
        Connections come in through MCP, REST APIs, the SDK and webhooks. You authorize a system once. Agents then
        find and use what it offers inside the limits you set, and the system itself does not have to change.
      </Head>
      <Section className="!pt-2">
        <div className="flex flex-wrap gap-2">
          <label className="grow basis-64"><span className="sr-only">Search integrations</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search integrations" className="h-12 w-full rounded-[8px] border-2 border-ink bg-surface px-4 text-[15px] outline-none placeholder:text-muted" /></label>
        </div>
        <div role="tablist" aria-label="Category" className="mt-3 flex flex-wrap gap-1.5">
          {['All', ...CATEGORIES].map((c) => <button key={c} role="tab" type="button" aria-selected={c === cat} onClick={() => setCat(c)} className={'rounded-[6px] border-[1.5px] border-ink px-2.5 py-1 text-[13px] font-medium ' + (c === cat ? 'bg-brand text-brand-ink' : 'bg-surface hover:bg-pop hover:text-pop-ink')}>{c}</button>)}
        </div>
        {list.length === 0 ? <p className="mt-10 text-ink-2">Nothing matches. Anything with an OpenAPI specification or an MCP server can still be added from the workspace.</p> : (
          <ul className="mt-8 grid gap-x-10 border-t-2 border-ink md:grid-cols-2">
            {list.map((i) => (
              <li key={i.id} className="grid grid-cols-[1fr_auto] gap-x-4 border-b border-line py-4">
                <span className="serif text-[20px]">{i.name}</span><span className="self-center text-[12.5px] text-muted">{i.category}</span>
                <span className="col-span-2 text-[14.5px] text-ink-2">{i.about}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-4 text-[13px] text-muted">Examples of what a workspace can connect. The open-source server ships the registry and the protocols; individual connectors are added per deployment.</p>
      </Section>
    </>
  );
}

/* ───────────────────────── Pricing ───────────────────────── */

const PLANS: { name: string; price: string; about: string; items: string[]; cta: React.ReactNode; hot?: boolean }[] = [
  { name: 'Open source', price: 'Free', about: 'Run it yourself. Apache-2.0.', hot: true, items: ['The full server and web workspace', 'Every crate: policy, delegation, audit, swarm, healing, learning', 'Your own model provider key', 'Community support on GitHub'], cta: <Button href={REPO} size="lg" className="w-full">Get the code</Button> },
  { name: 'Hosted', price: 'Not available yet', about: 'A managed workspace for teams.', items: ['We run and update Mycel for you', 'Sign-in and team workspaces', 'Usage-based billing', 'Pricing will be published before launch'], cta: <Button href={REPO} variant="quiet" size="lg" className="w-full">Watch the repository</Button> },
  { name: 'Enterprise', price: 'By agreement', about: 'Private deployment in your environment.', items: ['Runs in your cloud or data centre', 'Your identity provider and policies', 'Per-tenant isolation', 'Support terms agreed with you'], cta: <Button to="/enterprise" variant="outline" size="lg" className="w-full">See enterprise</Button> },
];

function Pricing() {
  useTitle('Pricing');
  return (
    <>
      <Head title={<>Free to run. <em>Honest about the rest.</em></>}>
        Mycel is open source today, and that is the only version you can use right now. A hosted service is planned
        and has no price yet, so none is shown here.
      </Head>
      <Section className="!pt-2">
        <ul className="grid gap-5 lg:grid-cols-3">
          {PLANS.map((p) => (
            <li key={p.name} className={'flex flex-col rounded-[12px] border-2 border-ink p-6 ' + (p.hot ? 'bg-pop text-pop-ink shadow-lift' : 'bg-surface')} data-theme={p.hot ? 'light' : undefined}>
              <h2 className="serif text-[22px]">{p.name}</h2>
              <p className="display mt-3 text-[2.4rem]">{p.price}</p>
              <p className="mt-1 text-[14.5px] text-ink-2">{p.about}</p>
              <ul className="mt-6 mb-8 grow space-y-2.5 border-t-[1.5px] border-ink pt-5 text-[14.5px]">{p.items.map((i) => <li key={i} className="flex gap-2.5"><Check size={16} className="mt-0.5 shrink-0" />{i}</li>)}</ul>
              {p.cta}
            </li>
          ))}
        </ul>
        <div className="mt-16"><Rows items={[['What does running it cost?', 'Your own infrastructure and whatever your model provider charges. Each objective has a budget ceiling that a swarm cannot raise.'], ['Is my data used for training?', 'No. Model training on your experience is optional and off unless you turn it on for models you own.'], ['Can I use one crate without the rest?', 'Yes. The crates are independent libraries, so you can add policy or delegation to an existing agent system.']]} /></div>
      </Section>
    </>
  );
}

/* ───────────────────────── Enterprise ───────────────────────── */

function Enterprise() {
  useTitle('Enterprise');
  return (
    <>
      <Head title={<>Autonomous work that stays <em>inside your walls.</em></>} cta={<Button href={REPO + '/issues'} size="lg">Start a conversation on GitHub</Button>}>
        Mycel runs as one service in your own environment, next to the systems it works with. Your identity provider
        says who people are, your policies say what agents may do, and the audit log stays with you.
      </Head>
      <Band>
        <div className="mx-auto max-w-[1360px] px-5 py-16 sm:px-8">
          <div className="rounded-[14px] border-2 border-dashed border-white p-5 sm:p-8" role="img" aria-label="Deployment diagram. Inside your environment: Mycel server, your tools and data, your identity provider, your model endpoint. Outside: external agents, reached only through an outbound policy.">
            <p className="font-mono text-[12px] text-muted">Your cloud or data centre</p>
            <div className="mt-4 grid gap-4 md:grid-cols-[1fr_1.3fr_1fr]">
              <ul className="space-y-3 self-center">{['Identity provider', 'Policies (YAML)'].map((x) => <li key={x} className="rounded-[8px] border-2 border-white px-4 py-3 text-[14.5px] font-medium">{x}</li>)}</ul>
              <div data-theme="light" className="rounded-[10px] border-2 border-ink bg-pop p-5 text-pop-ink shadow-lift">
                <p className="font-display text-[26px] leading-none font-bold">mycel</p>
                <ul className="mt-3 space-y-1 text-[13.5px]"><li>Policy engine and delegation</li><li>Swarm runtime, per-tenant registry</li><li>Hash-chained audit log</li></ul>
              </div>
              <ul className="space-y-3 self-center">{['Your tools and data', 'Your model endpoint'].map((x) => <li key={x} className="rounded-[8px] border-2 border-white px-4 py-3 text-[14.5px] font-medium">{x}</li>)}</ul>
            </div>
          </div>
          <p className="mt-4 text-center text-[14px] text-ink-2">External agents sit outside the boundary. They receive only what an outbound policy and a person have approved.</p>
        </div>
      </Band>
      <Section>
        <Rows items={[
          ['Private deployment', 'A single Rust binary and a database. No call leaves your network except to the model endpoint you configure.'],
          ['Tenant isolation', 'Discovery, audit and trust are scoped per tenant. One tenant cannot discover, read the audit log of, or forge grants for another.'],
          ['Governance', 'Policies are declarative files you can review and version. Every authorization decision is written to a tamper-evident log with its reason.'],
          ['Working across teams', 'Projects group objectives, connections and knowledge. Delegation lets a team lend an agent part of its authority without handing over credentials.'],
          ['What is not built yet', 'Single sign-on, role management screens and a hosted control plane are on the roadmap and are not in the open-source server today.'],
        ]} />
      </Section>
    </>
  );
}

/* ───────────────────────── Security ───────────────────────── */

function SecurityPage() {
  useTitle('Security');
  return (
    <>
      <Head title={<>No component can <em>widen its own permissions.</em></>}>
        That includes the language model. Agents propose actions. A deterministic policy engine decides, a runtime
        enforces budgets and lifecycles, and an evaluator validates results before anything learned is reused.
      </Head>
      <Section className="!pt-2">
        <ol className="grid gap-[2px] overflow-hidden rounded-[12px] border-2 border-ink bg-ink shadow-lift md:grid-cols-4">
          {[['Agent', 'Decides what expertise is needed and what to attempt.', 'bg-surface'], ['Policy engine', 'Answers allow, deny or require approval, with a reason code.', 'bg-pop text-pop-ink'], ['Runtime', 'Enforces spawn limits, suspension, termination and budget.', 'bg-lilac text-[#111014]'], ['Evaluator', 'Validates an outcome or a learned improvement before promotion.', 'bg-surface']].map(([name, what, cls], i) => (
            <li key={name} className={'p-5 ' + cls}><span className="num font-mono text-[12px] opacity-70">Step {i + 1}</span><h2 className="serif mt-1 text-[22px]">{name}</h2><p className="mt-2 text-[14.5px] opacity-85">{what}</p></li>
          ))}
        </ol>
      </Section>
      <Boundaries />
      <Section className="!pt-0">
        <Rows items={[
          ['Delegation only narrows', 'A child grant can reduce capabilities, resources, lifetime or context. It can never add to them. Grants are signed with EdDSA and the whole chain is verified.'],
          ['Discovery is not access', 'The registry tells an agent that a capability exists. Using it is a separate decision made by policy on every call.'],
          ['External results are untrusted', 'Output from an agent outside your organization is treated as untrusted input until an internal agent verifies it.'],
          ['Repairs wait for approval', 'Recovering a task is automatic and stays inside existing permissions. Changing software permanently goes through a separate pipeline that a person approves.'],
          ['Reporting a vulnerability', <>Open a private security advisory on <a className="text-brand underline" href={REPO + '/security/advisories/new'}>GitHub</a>.</>],
          ['What we do not claim', 'Mycel is early-stage software. It has no third-party audit or compliance certification yet.'],
        ]} />
      </Section>
    </>
  );
}

/* ───────────────────────── Docs, blog, about, changelog ───────────────────────── */

function Docs() {
  useTitle('Documentation');
  const steps: [string, string][] = [['Get the code and run the tests', 'git clone https://github.com/swaroski/mycel\ncd mycel && cargo test --workspace'], ['Build the web workspace', 'cd web && npm install && npm run build && cd ..'], ['Start the server', 'cargo run -p mycel-server\n# open http://127.0.0.1:4000'], ['Use a real model (optional)', 'ANTHROPIC_API_KEY=... cargo run -p mycel-server']];
  return (
    <div className="mx-auto grid max-w-[1360px] gap-10 px-5 py-16 sm:px-8 lg:grid-cols-[15rem_1fr]">
      <nav aria-label="Documentation" className="lg:sticky lg:top-24 lg:self-start">
        <h2 className="text-[13px] text-muted">Documentation</h2>
        <ul className="mt-3 space-y-2 text-[15px] font-medium">
          <li><a href="#quickstart" className="hover:underline">Quickstart</a></li>
          <li><a href="#concepts" className="hover:underline">Concepts</a></li>
          <li><a href="#reference" className="hover:underline">Reference</a></li>
        </ul>
      </nav>
      <article className="max-w-[72ch]">
        <h1 className="display text-[clamp(2.4rem,6vw,4rem)]">Documentation</h1>
        <h2 id="quickstart" className="serif mt-12 scroll-mt-24 text-[28px]">Quickstart</h2>
        <p className="mt-2 text-[16px] text-ink-2">You need Rust 1.89 and a current Node.js release. The server stores everything in one SQLite file.</p>
        <ol className="mt-6 space-y-6">{steps.map(([t, c], i) => <li key={t}><p className="mb-2 font-semibold"><span className="num mr-2 inline-grid size-6 place-items-center rounded-full border-[1.5px] border-ink bg-pop text-[12px] text-pop-ink">{i + 1}</span>{t}</p><Code title="shell">{c}</Code></li>)}</ol>
        <h2 id="concepts" className="serif mt-14 scroll-mt-24 text-[28px]">Concepts</h2>
        <dl className="mt-4 space-y-4 text-[16px]">
          {[['Objective', 'An outcome you ask for. It carries a budget and the permissions you delegate to it.'], ['Swarm', 'The agents assembled for one objective. They claim tasks from a shared board and message each other directly.'], ['Capability', 'Something a tool or agent can do, registered so others can discover it.'], ['Grant', 'A signed, narrowing delegation of authority from a user or agent to another agent.'], ['Skill', 'A procedure that worked, passed an evaluator and is versioned for reuse.']].map(([k, v]) => <div key={k}><dt className="font-semibold">{k}</dt><dd className="text-ink-2">{v}</dd></div>)}
        </dl>
        <h2 id="reference" className="serif mt-14 scroll-mt-24 text-[28px]">Reference</h2>
        <ul className="mt-4 space-y-2 text-[16px]">
          {[['README: crates and usage', REPO + '#readme'], ['Architecture', REPO + '/blob/main/ARCHITECTURE.md'], ['Roadmap and acceptance criteria', REPO + '/blob/main/ROADMAP.md']].map(([t, h]) => <li key={t}><a href={h} className="font-medium text-brand underline">{t}</a></li>)}
          <li><Link to="/developers" className="font-medium text-brand underline">API and policy examples</Link></li>
        </ul>
      </article>
    </div>
  );
}

function Blog() {
  useTitle('Blog');
  return (
    <article className="mx-auto max-w-[1360px] px-5 py-16 sm:px-8">
      <p className="text-[14px] text-muted">Blog · 21 December 2026</p>
      <h1 className="display mt-3 max-w-[20ch] text-[clamp(2.4rem,6.5vw,4.6rem)]">Why Mycel is infrastructure and <em>not a framework</em></h1>
      <div className="mt-10 grid gap-10 lg:grid-cols-[1fr_18rem]">
        <div className="max-w-[66ch] space-y-5 font-display text-[19px] leading-[1.65]">
          <p>Most agent systems are built as a pipeline: one orchestrator, a fixed set of workers, a graph somebody drew in advance. That holds up until a task needs a capability nobody planned for, or help from another organization, or a way around a tool that just failed.</p>
          <p>We started from the authorization problem. If agents are going to create other agents, something has to guarantee that authority only shrinks as it is handed down. So the first thing in the repository was the delegation core: signed grants, attenuation, chain verification and a hash-chained audit log.</p>
          <p>The other pieces were added on top of that core: a runtime that bounds spawning by budget, a registry where discovery is kept apart from access, peer messaging with independent verification, federation with outside agents, recovery that reroutes inside existing permissions, and learning that promotes a skill only after an evaluator accepts it.</p>
          <p>None of this asks you to adopt a new framework. Mycel sits beside the orchestration graph, tools and model provider you already have. The workspace on this site is one application built on those crates. The repository also has two test scenarios that wire every crate together, a research summarizer and a trading swarm.</p>
          <p>It is early. Each server belongs to one company, whose people sign in with a link and a role. Several screens in the workspace still show demonstration data, labelled as such. The roadmap in the repository says what comes next.</p>
        </div>
        <aside className="self-start rounded-[10px] border-2 border-ink bg-pop p-5 text-pop-ink shadow-lift">
          <p className="serif text-[20px] leading-tight">Read the code this post describes.</p>
          <Button href={REPO} variant="quiet" className="mt-4">Open the repository</Button>
        </aside>
      </div>
    </article>
  );
}

function About() {
  useTitle('About');
  return (
    <>
      <Head title={<>Named after the network <em>under the forest.</em></>}>
        Mycelium is the web of threads that links fungi and trees underground. It grows toward what it needs, routes
        around damage and has no centre. We wanted software agents to cooperate the same way.
      </Head>
      <Band theme="light">
        <Section>
          <p className="display max-w-[24ch] text-[clamp(1.9rem,4.4vw,3.4rem)] text-pop-ink">Agents should be able to find what they need, work with strangers and survive failure, while authority stays where people put it.</p>
        </Section>
      </Band>
      <Section>
        <Rows items={[
          ['What it is', 'An open-source project: a set of Rust crates, a server and this workspace. It is early-stage and built in the open.'],
          ['What we believe', 'Autonomy is only useful when its limits are enforced by something other than the model that wants to act.'],
          ['How to take part', <>Read the code, open an issue or send a pull request on <a className="text-brand underline" href={REPO}>GitHub</a>.</>],
          ['Licence', 'Apache-2.0. Use it commercially, change it, ship it.'],
        ]} />
      </Section>
    </>
  );
}

const LOG: [string, string, string[]][] = [
  ['21 December 2026', 'Web workspace', ['A new website and application: objective composer, live swarm graph with five layouts and replay, an operations dashboard, fleet limits, approval inbox, automations, skills, memory, connections and security screens.', 'The local workspace reads from the server. Screens without an API yet show labelled demonstration data.']],
  ['20 December 2026', 'Trading reference scenario', ['Added mycel-trading, a second reference scenario, and a dashboard documentation page.']],
  ['20 December 2026', 'Phases 1 to 7', ['Adaptive runtime, collaborative swarms, federation, self-healing, continual learning, a reference application and multi-tenancy hardening.']],
  ['20 December 2026', 'Authorization core', ['Identity, delegation with attenuation, chain verification, trust store, policy engine and hash-chained audit, seeded from AgentRelay.']],
];

function Changelog() {
  useTitle('Changelog');
  return (
    <div className="mx-auto max-w-[1360px] px-5 py-16 sm:px-8">
      <h1 className="display text-[clamp(2.4rem,6vw,4rem)]">Changelog</h1>
      <ol className="mt-12 ml-2 max-w-3xl border-l-2 border-ink">
        {LOG.map(([date, title, items], i) => (
          <li key={title} className="relative pb-12 pl-8 last:pb-0">
            <span className={'absolute top-1.5 -left-[9px] size-4 rounded-full border-2 border-ink ' + (i === 0 ? 'bg-pop' : 'bg-brand')} />
            <p className="text-[13.5px] text-muted">{date}</p>
            <h2 className="serif text-[26px]">{title}</h2>
            <ul className="mt-2 space-y-2 text-[15.5px] text-ink-2">{items.map((x) => <li key={x}>{x}</li>)}</ul>
          </li>
        ))}
      </ol>
      <p className="mt-10 text-[14px] text-muted">Taken from the commit history. <a className="text-brand underline" href={REPO + '/commits/main'}>See every commit</a></p>
    </div>
  );
}

function SignIn() {
  useTitle('Sign in');
  return (
    <div className="mx-auto grid min-h-[70vh] max-w-xl place-items-center px-5 py-16">
      <div className="w-full rounded-[12px] border-2 border-ink bg-surface p-7 shadow-lift">
        <h1 className="display text-[2.4rem]">Open your workspace</h1>
        <p className="mt-3 text-[15.5px] text-ink-2">On your own computer, Mycel opens without a sign-in and nobody else can reach it. On a server, the owner signs in with an access token and invites the others, each with a role. This website shows a demonstration.</p>
        <Button to="/app" size="lg" className="mt-6 w-full">Continue to the workspace <ArrowRight size={16} /></Button>
      </div>
    </div>
  );
}

function NotFound() {
  useTitle('Page not found');
  return (
    <Head title={<>This page did not <em>grow here.</em></>} cta={<Button to="/" size="lg">Back to the homepage</Button>}>
      The address may be mistyped, or the page may have moved.
    </Head>
  );
}

export default function Pages() {
  return (
    <Routes>
      <Route path="product" element={<Product />} />
      <Route path="solvers" element={<SolversPage />} />
      <Route path="solutions" element={<SolutionIndex />} />
      <Route path="solutions/:slug" element={<Solution />} />
      <Route path="developers" element={<Developers />} />
      <Route path="integrations" element={<Integrations />} />
      <Route path="pricing" element={<Pricing />} />
      <Route path="enterprise" element={<Enterprise />} />
      <Route path="security" element={<SecurityPage />} />
      <Route path="docs" element={<Docs />} />
      <Route path="blog" element={<Blog />} />
      <Route path="about" element={<About />} />
      <Route path="changelog" element={<Changelog />} />
      <Route path="signin" element={<SignIn />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
