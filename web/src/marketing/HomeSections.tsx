import { ArrowRight, Check } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useInView, useSize } from '../lib/hooks';
import { Button } from '../components/ui';

export function Section({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <section className={'mx-auto max-w-[1360px] px-5 py-24 sm:px-8 sm:py-32 ' + className}>{children}</section>;
}

export function H2({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <h2 className={'display text-[clamp(2.4rem,5.6vw,4.5rem)] ' + className}>{children}</h2>;
}

/* ───────────────────────── What it solves ───────────────────────── */

const SOLVES: [string, string][] = [
  ['You split a job into prompts and carry results between tools yourself.', 'You state the outcome once. Agents divide the work between them.'],
  ['A workflow has to be drawn step by step before it can run.', 'The team forms around the task and changes shape as the task does.'],
  ['One failed API call stops the whole run.', 'Agents reroute to another permitted source and keep going.'],
  ['Every run starts from zero.', 'What worked is kept as a validated skill for the next run.'],
];

export function Solves() {
  return (
    <Section className="!pt-8">
      <div className="grid gap-x-10 gap-y-8 lg:grid-cols-12">
        <H2 className="lg:col-span-7">
          Real work is too big for one prompt and too varied for <em>one workflow.</em>
        </H2>
        <p className="max-w-[46ch] self-end text-[16px] text-ink-2 lg:col-span-5">
          Chat assistants answer one question at a time. Workflow builders run only the steps somebody drew in advance.
          The jobs that take a team days sit between the two, and those are the jobs Mycel is for.
        </p>
      </div>
      <div className="mt-14 border-t border-ink" role="table" aria-label="How the work changes with Mycel">
        <div role="row" className="hidden grid-cols-2 gap-10 border-b border-line py-3 text-[12.5px] text-muted md:grid">
          <span role="columnheader">Today</span>
          <span role="columnheader">With Mycel</span>
        </div>
        {SOLVES.map(([before, after]) => (
          <div role="row" key={before} className="grid gap-x-10 gap-y-1 border-b border-line py-5 md:grid-cols-2">
            <p role="cell" className="text-[15.5px] text-muted">{before}</p>
            <p role="cell" className="serif text-[19px] leading-snug sm:text-[21px]">{after}</p>
          </div>
        ))}
      </div>
    </Section>
  );
}

/* ───────────────────────── Work without limits ───────────────────────── */

export const EXAMPLES = [
  {
    field: 'Software',
    objective: 'Investigate new production errors, write the fix and open a pull request.',
    agents: ['Error triager', 'Code reader', 'Fix author', 'Test runner', 'Reviewer'],
    tools: ['GitHub', 'Sentry', 'CI runner', 'Sandboxed shell'],
    steps: ['Groups new Sentry errors by root cause', 'Reads the code path behind the largest group', 'Writes a patch and a regression test in a sandbox', 'Runs the suite, then asks before opening the pull request'],
    deliverable: ['Reviewed pull request', 'The patch, its tests and a short account of what failed and why.'],
  },
  {
    field: 'SEO',
    objective: 'Find out why organic traffic dropped, fix the technical causes and measure the recovery.',
    agents: ['Analytics investigator', 'Technical auditor', 'Content analyst', 'Verifier'],
    tools: ['Search Console', 'Analytics', 'Site crawler', 'CMS'],
    steps: ['Dates the drop and finds the pages behind it', 'Crawls the site for indexing and template problems', 'Proposes fixes and applies the ones you approve', 'Tracks the same pages for four weeks afterwards'],
    deliverable: ['Recovery plan and follow-up report', 'Causes ranked by lost visits, the fixes made, and what the numbers did next.'],
  },
  {
    field: 'Marketing',
    objective: 'Research competitors, develop a campaign and produce the videos for it.',
    agents: ['Competitor researcher', 'Concept writer', 'Scriptwriter', 'Video producer', 'Brand reviewer'],
    tools: ['Video generation model', 'Image generation model', 'Voice model', 'Meta Ads', 'Analytics'],
    steps: ['Studies what competitors are running and where', 'Writes campaign concepts and scripts for you to choose from', 'Generates images, video and voiceover through connected models', 'Publishes what you approve and reports how it performs'],
    deliverable: ['Campaign with finished videos', 'Scripts, edited videos, the publishing plan and a performance report.'],
  },
  {
    field: 'Sales',
    objective: 'Find qualified prospects, research each business and draft personal outreach.',
    agents: ['Prospect finder', 'Company researcher', 'Outreach writer', 'Reply analyst'],
    tools: ['Salesforce', 'Web search', 'Email drafts'],
    steps: ['Builds a list that matches your best customers', 'Researches what each company is working on', 'Drafts a first message per prospect for you to send', 'Learns from replies which approaches convert'],
    deliverable: ['Prospect list with drafts', 'Accounts, the reason each one fits, and a message ready for your review.'],
  },
  {
    field: 'Procurement',
    objective: 'Compare suppliers, read the contracts and show where we can save.',
    agents: ['Supplier analyst', 'Contract reader', 'Risk checker', 'Verifier'],
    tools: ['ERP', 'Contract folder', 'Supplier portals'],
    steps: ['Compares quotes on like-for-like terms', 'Reads renewal, penalty and exit clauses', 'Flags supplier and concentration risks', 'Recomputes every saving independently'],
    deliverable: ['Supplier comparison', 'Savings ranked by amount, with the clause and the risk behind each.'],
  },
  {
    field: 'IT operations',
    objective: 'Detect failing services, trace their dependencies and carry out approved fixes.',
    agents: ['Health monitor', 'Dependency tracer', 'Remediator', 'Verifier'],
    tools: ['Monitoring', 'Service catalog', 'Cloud console', 'Runbooks'],
    steps: ['Notices a service degrading', 'Traces which upstream dependency is at fault', 'Proposes a remediation from your runbooks', 'Executes it once you approve, then confirms health'],
    deliverable: ['Incident record', 'What failed, what was done about it, who approved it and when.'],
  },
  {
    field: 'Trading',
    objective: 'Monitor markets, evaluate opportunities and test strategies in paper trading.',
    agents: ['Market monitor', 'Strategy evaluator', 'Risk checker', 'Reporter'],
    tools: ['Market data API', 'Backtest engine', 'Paper trading account'],
    steps: ['Watches the instruments you list', 'Assembles specialists when a setup appears', 'Backtests the idea and checks it against your risk limits', 'Trades it on paper only, unless you approve more'],
    deliverable: ['Strategy review', 'Each idea tested, its paper results and the risks it carries.'],
  },
  {
    field: 'Compliance',
    objective: 'Check our systems against regulatory requirements and plan how to close the gaps.',
    agents: ['Requirement mapper', 'Systems inspector', 'Gap analyst', 'Verifier'],
    tools: ['Cloud platforms', 'Identity provider', 'Policy documents'],
    steps: ['Maps each requirement to a control', 'Inspects system configuration against the controls', 'Lists the gaps with their evidence', 'Runs again on a schedule and reports changes'],
    deliverable: ['Gap report and remediation plan', 'Every gap, the evidence for it, an owner and a proposed fix.'],
  },
  {
    field: 'Competitive intelligence',
    objective: "Track competitors' pricing, releases and reviews, and propose responses.",
    agents: ['Pricing watcher', 'Release tracker', 'Review reader', 'Strategist'],
    tools: ['Web search', 'Review sites', 'Slack'],
    steps: ['Checks pricing pages every morning', 'Reads changelogs and launch posts', 'Summarizes what customers praise and complain about', 'Proposes a response when something material changes'],
    deliverable: ['Weekly competitor brief', 'What changed, why it matters to you and what to do about it.'],
  },
];

export function WorkWithoutLimits() {
  const [i, setI] = useState(0);
  const ex = EXAMPLES[i];
  return (
    <Section>
      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-12">
        <H2 className="lg:col-span-7">Work without limits.</H2>
        <p className="max-w-[44ch] self-end text-[16px] text-ink-2 lg:col-span-5">
          If you can describe the outcome and connect the tools, Mycel can organize the work. These are some of
          the jobs teams hand it. Pick one to see how it runs.
        </p>
      </div>
      <div className="mt-14 grid border-t border-ink lg:grid-cols-12">
        <div role="tablist" aria-label="Example objectives" aria-orientation="vertical" className="lg:col-span-6 lg:border-r lg:border-line">
          {EXAMPLES.map((e, n) => (
            <button
              key={e.objective}
              role="tab"
              type="button"
              id={`ex-tab-${n}`}
              aria-selected={n === i}
              aria-controls="ex-panel"
              onClick={() => setI(n)}
              onKeyDown={(ev) => {
                const d = ev.key === 'ArrowDown' ? 1 : ev.key === 'ArrowUp' ? -1 : 0;
                if (!d) return;
                ev.preventDefault();
                const next = (n + d + EXAMPLES.length) % EXAMPLES.length;
                setI(next);
                document.getElementById(`ex-tab-${next}`)?.focus();
              }}
              tabIndex={n === i ? 0 : -1}
              className={
                'group flex w-full items-baseline gap-4 border-b border-line px-0 py-4 text-left transition-[background-color,color,padding] duration-300 ease-out-expo ' +
                (n === i ? 'bg-brand px-4 text-brand-ink lg:px-6' : 'text-ink hover:px-2')
              }
            >
              <span className="serif w-36 shrink-0 text-[17px] leading-snug sm:w-44 sm:text-[21px]">{e.field}</span>
              <span className={'hidden text-[13.5px] leading-snug sm:block ' + (n === i ? 'opacity-85' : 'text-muted')}>{e.objective}</span>
            </button>
          ))}
        </div>
        <div id="ex-panel" role="tabpanel" aria-labelledby={`ex-tab-${i}`} key={i} className="fade-in lg:col-span-6 lg:pl-10">
          <p className="serif pt-7 text-[22px] leading-snug sm:text-[26px]">{ex.objective}</p>
          <dl className="grid grid-cols-[6.5rem_1fr] gap-y-6 py-7 text-[14px]">
            <dt className="text-muted">Agents</dt>
            <dd className="flex flex-wrap gap-x-4 gap-y-1.5">
              {ex.agents.map((a) => (
                <span key={a} className="inline-flex items-center gap-1.5">
                  <span className="size-2 rounded-full bg-brand" />
                  {a}
                </span>
              ))}
            </dd>
            <dt className="text-muted">Tools</dt>
            <dd className="flex flex-wrap gap-x-4 gap-y-1.5 font-mono text-[12.5px] text-ink-2">
              {ex.tools.map((a) => (
                <span key={a} className="inline-flex items-center gap-1.5">
                  <span className="size-1.5 border border-brand" />
                  {a}
                </span>
              ))}
            </dd>
            <dt className="text-muted">How it runs</dt>
            <dd>
              <ol className="space-y-2">
                {ex.steps.map((s, n) => (
                  <li key={s} className="flex gap-3">
                    <span className="num w-4 shrink-0 font-mono text-[12px] leading-[1.75] text-muted">{n + 1}</span>
                    {s}
                  </li>
                ))}
              </ol>
            </dd>
          </dl>
          <div className="overflow-hidden rounded-[8px] border-2 border-ink bg-surface shadow-lift">
            <div className="border-b-2 border-ink bg-pop px-4 py-1.5 font-mono text-[10.5px] text-pop-ink">You receive</div>
            <div className="p-4">
              <p className="serif text-[22px] leading-tight">{ex.deliverable[0]}</p>
              <p className="mt-1.5 max-w-[52ch] text-[13.5px] text-ink-2">{ex.deliverable[1]}</p>
            </div>
          </div>
          <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
            <Button to={'/app?objective=' + encodeURIComponent(ex.objective)}>
              Try this objective <ArrowRight size={15} />
            </Button>
            <p className="font-mono text-[10.5px] text-muted">Illustrative run. Names and figures are examples.</p>
          </div>
        </div>
      </div>
    </Section>
  );
}

/* ───────────────────────── Capability packs ───────────────────────── */

export const PACKS: { name: string; objective: string; parts: [string, string, string[]][] }[] = [
  {
    name: 'Marketing',
    objective: 'Research three competitors, then produce and publish a 30-second video for the spring launch.',
    parts: [
      ['Tools', 'What agents can use', ['Video generation', 'Image generation', 'Competitor research', 'Meta Ads', 'Analytics APIs']],
      ['Skills', 'What they know how to do', ['Copywriting', 'Storyboarding', 'UGC creation', 'Campaign optimization']],
      ['Knowledge', 'What they should know about you', ['Brand guidelines', 'Advertising policies', 'Audience profiles']],
      ['Guardrails', 'What they may not do alone', ['Spending limits', 'Publishing needs approval']],
      ['Evaluators', 'How the work is judged', ['Brand consistency', 'Creative quality', 'Campaign performance']],
    ],
  },
  {
    name: 'SEO',
    objective: 'Find out why organic traffic dropped, fix the technical causes and measure the recovery.',
    parts: [
      ['Tools', 'What agents can use', ['Search Console', 'Analytics', 'Site crawler', 'SERP data']],
      ['Skills', 'What they know how to do', ['Technical audits', 'Content gap analysis', 'Internal linking']],
      ['Knowledge', 'What they should know about you', ['Site architecture', 'Target queries', 'Past site changes']],
      ['Guardrails', 'What they may not do alone', ['CMS edits need approval', 'Crawl rate limits']],
      ['Evaluators', 'How the work is judged', ['Indexation checks', 'Ranking recovery', 'Traffic recovery']],
    ],
  },
  {
    name: 'Tax audit',
    objective: "Audit last year's filings against the ledger and list every discrepancy with its rule.",
    parts: [
      ['Tools', 'What agents can use', ['Ledger API', 'Document reading', 'Filing exports']],
      ['Skills', 'What they know how to do', ['Reconciliation', 'Sampling', 'Anomaly detection']],
      ['Knowledge', 'What they should know about you', ['Tax rules for your jurisdictions', 'Chart of accounts', 'Prior filings']],
      ['Guardrails', 'What they may not do alone', ['Ledgers are read-only', 'Nothing is filed without sign-off']],
      ['Evaluators', 'How the work is judged', ['Recomputed totals', 'A rule cited for every finding']],
    ],
  },
  {
    name: 'Sales',
    objective: 'Find 40 qualified prospects in logistics software and draft personal outreach for each.',
    parts: [
      ['Tools', 'What agents can use', ['CRM', 'Company data', 'Web research', 'Email drafts']],
      ['Skills', 'What they know how to do', ['Prospect qualification', 'Account research', 'Personalized outreach']],
      ['Knowledge', 'What they should know about you', ['Ideal customer profile', 'Product positioning', 'Past wins and losses']],
      ['Guardrails', 'What they may not do alone', ['Sending needs approval', 'Do-not-contact lists', 'Daily contact limits']],
      ['Evaluators', 'How the work is judged', ['Fit against your profile', 'Factual accuracy', 'Reply and conversion rates']],
    ],
  },
  {
    name: 'Trading',
    objective: 'Evaluate a momentum strategy on large-cap stocks and test it in paper trading.',
    parts: [
      ['Tools', 'What agents can use', ['Market data API', 'Backtest engine', 'Paper trading account', 'News feed']],
      ['Skills', 'What they know how to do', ['Signal research', 'Backtesting', 'Risk analysis']],
      ['Knowledge', 'What they should know about you', ['Your risk limits', 'Strategy notes', 'Instrument universe']],
      ['Guardrails', 'What they may not do alone', ['Paper account only', 'Position limits', 'Real orders need approval']],
      ['Evaluators', 'How the work is judged', ['Backtests rerun independently', 'Drawdown limits', 'Out-of-sample results']],
    ],
  },
  {
    name: 'Software engineering',
    objective: 'Investigate new production errors, write the fix and open a pull request.',
    parts: [
      ['Tools', 'What agents can use', ['GitHub', 'Sentry', 'CI runner', 'Sandboxed shell']],
      ['Skills', 'What they know how to do', ['Root-cause analysis', 'Patching', 'Test writing', 'Code review']],
      ['Knowledge', 'What they should know about you', ['Architecture notes', 'Coding standards', 'Runbooks']],
      ['Guardrails', 'What they may not do alone', ['Branches only', 'Pull requests need approval']],
      ['Evaluators', 'How the work is judged', ['Test suite', 'Independent review', 'Regression checks']],
    ],
  },
];

const PART_STYLE = ['bg-brand text-brand-ink', 'bg-lilac text-[#111014]', 'bg-lilac-wash text-ink', 'bg-pop text-pop-ink', 'bg-surface text-ink'];

export function Packs() {
  const [i, setI] = useState(0);
  const pack = PACKS[i];
  return (
    <Section>
      <div className="grid gap-x-10 gap-y-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <H2>
            You configure capabilities, <em>not a workflow.</em>
          </H2>
          <p className="mt-6 max-w-[46ch] text-[16px] text-ink-2">
            A capability pack prepares Mycel for one field. It bundles the tools, skills, knowledge, guardrails and
            evaluators that field needs. Mycel still decides which agents to create and how to reach each objective.
          </p>
          <p className="mt-4 max-w-[46ch] text-[16px] text-ink-2">
            Packs are optional. Without one, Mycel works with whatever you have connected.
          </p>
          <div role="tablist" aria-label="Capability pack" className="mt-8 flex flex-wrap gap-2">
            {PACKS.map((p, n) => (
              <button
                key={p.name}
                role="tab"
                type="button"
                aria-selected={n === i}
                aria-controls="pack-panel"
                onClick={() => setI(n)}
                className={'press rounded-[6px] px-3.5 py-2 text-[14.5px] font-semibold ' + (n === i ? 'bg-brand text-brand-ink' : 'bg-surface text-ink')}
              >
                {p.name}
              </button>
            ))}
          </div>
        </div>
        <div id="pack-panel" role="tabpanel" className="lg:col-span-7">
          <div className="overflow-hidden rounded-[12px] border-2 border-ink shadow-lift">
            <div className="flex items-baseline justify-between gap-4 border-b-2 border-ink bg-ink px-5 py-3 text-paper">
              <h3 className="serif text-[22px]">{pack.name} pack</h3>
              <span className="font-mono text-[11px] opacity-75">5 parts</span>
            </div>
            <dl key={i}>
              {pack.parts.map(([name, about, items], n) => (
                <div key={name} className={'fade-in grid gap-x-6 gap-y-1.5 border-b-2 border-ink px-5 py-4 last:border-b-0 sm:grid-cols-[11rem_1fr] ' + PART_STYLE[n]} style={{ animationDelay: `${n * 60}ms` }}>
                  <dt>
                    <span className="serif block text-[20px] leading-tight">{name}</span>
                    <span className="text-[12.5px] opacity-75">{about}</span>
                  </dt>
                  <dd className="flex flex-wrap content-center gap-1.5">
                    {items.map((it) => (
                      <span key={it} className="rounded-[5px] border-[1.5px] border-current px-2 py-0.5 text-[13.5px] font-medium">{it}</span>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
          <p className="mt-5 text-[14.5px] text-ink-2">
            <span className="text-muted">With this pack you could ask:</span> <span className="serif text-[17px] text-ink">{pack.objective}</span>
          </p>
          <Button to={'/app?objective=' + encodeURIComponent(pack.objective)} variant="quiet" className="mt-3">
            Start with this objective <ArrowRight size={15} />
          </Button>
        </div>
      </div>
    </Section>
  );
}

/* ───────────────────────── Connect everything ───────────────────────── */

const RAW_CONNECTORS: [string, string, string][] = [
  ['MCP servers', 'protocol', 'Any Model Context Protocol server becomes a set of tools agents can discover.'],
  ['REST APIs', 'protocol', 'Import an OpenAPI specification and each operation becomes a capability.'],
  ['Databases', 'data', 'Postgres, warehouses and files, with read and write scopes kept separate.'],
  ['External A2A agents', 'federation', 'Agents run by other teams or companies join a task across a verified trust boundary.'],
  ['GitHub', 'application', 'Read code, open branches and pull requests under the permissions you delegate.'],
  ['Slack', 'application', 'Agents report progress and ask for decisions where your team already talks.'],
  ['Salesforce', 'application', 'Accounts, pipeline and notes as context for research and sales work.'],
  ['Webhooks', 'events', 'An event in another system can start a task, and a finished task can call back.'],
  ['Cloud platforms', 'infrastructure', 'AWS, Google Cloud and Azure resources, reached through scoped credentials.'],
  ['Custom applications', 'sdk', 'Wrap an internal system with the SDK and register it like any other provider.'],
];

export const CONNECTORS = RAW_CONNECTORS.map(([name, kind, note], i) => {
  const a = (i / RAW_CONNECTORS.length) * Math.PI * 2 - Math.PI / 2;
  return { name, kind, note, pos: [50 + Math.cos(a) * 45, 50 + Math.sin(a) * 45] as [number, number] };
});

const INTEGRATE = [
  ['Connect once', 'Authorize a system through MCP, a REST API, the SDK or a webhook. Where a compatible interface already exists, nothing in that system has to change.'],
  ['Agents discover', 'Each connection registers what it can do. When a task needs something, agents search that registry for it.'],
  ['Used within limits', 'Finding a capability grants nothing. Every call is checked against the permissions you delegated to that task.'],
];

export function Connect() {
  const [ref, seen] = useInView<HTMLDivElement>();
  const [hot, setHot] = useState(0);
  return (
    <div className="border-y border-line bg-surface">
      <Section>
        <div className="grid items-center gap-x-10 gap-y-12 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <H2>Connect everything.</H2>
            <p className="mt-6 max-w-[44ch] text-[16px] text-ink-2">
              Mycel works with the systems you already run. You authorize a connection once, and from then on agents
              can find and use what it offers, inside the boundaries you set.
            </p>
            <div className="mt-8 min-h-[7.5rem] border-t border-ink pt-4" aria-live="polite">
              <p className="font-mono text-[11px] text-muted">{CONNECTORS[hot].kind}</p>
              <p className="serif mt-1 text-[24px] leading-tight">{CONNECTORS[hot].name}</p>
              <p className="mt-1.5 max-w-[46ch] text-[14px] text-ink-2">{CONNECTORS[hot].note}</p>
            </div>
            <Link to="/integrations" className="mt-6 inline-flex items-center gap-1.5 text-[14px] font-medium text-brand underline">
              Browse integrations <ArrowRight size={14} />
            </Link>
          </div>
          <div ref={ref} className="relative mx-auto aspect-square w-full max-w-[34rem] [--rx:0.74] sm:[--rx:1] lg:col-span-7">
            <svg viewBox="0 0 100 100" aria-hidden className="absolute inset-0 size-full [transform:scaleX(var(--rx))]">
              {CONNECTORS.map((c, n) => {
                const [x, y] = c.pos;
                const bend = n % 2 ? 7 : -7;
                const mx = (50 + x) / 2 - ((y - 50) / 50) * bend;
                const my = (50 + y) / 2 + ((x - 50) / 50) * bend;
                return (
                  <path
                    key={c.name}
                    d={`M50 50 Q${mx} ${my} ${x} ${y}`}
                    pathLength={1}
                    className="hypha"
                    style={{
                      strokeDashoffset: seen ? 0 : 1,
                      strokeWidth: n === hot ? 0.8 : 0.35,
                      opacity: !seen ? 0 : n === hot ? 1 : 0.4,
                      transition: `stroke-dashoffset 1.4s var(--ease-out-expo) ${n * 0.07}s, stroke-width 0.3s, opacity 0.3s`,
                    }}
                  />
                );
              })}
            </svg>
            <div className="absolute top-1/2 left-1/2 -translate-1/2 rounded-[8px] border-2 border-ink bg-brand px-4 py-3 text-brand-ink shadow-lift">
              <span className="font-display text-[25px] leading-none font-bold tracking-[-0.02em]">mycel</span>
            </div>
            {CONNECTORS.map((c, n) => (
              <button
                key={c.name}
                type="button"
                onMouseEnter={() => setHot(n)}
                onFocus={() => setHot(n)}
                onClick={() => setHot(n)}
                aria-pressed={n === hot}
                className={
                  'absolute -translate-1/2 rounded-[6px] border-[1.5px] border-ink px-2 py-1 text-[11.5px] font-semibold whitespace-nowrap transition-[background-color,color,opacity,box-shadow] duration-200 sm:px-2.5 sm:py-1.5 sm:text-[13.5px] ' +
                  (n === hot ? 'bg-pop text-pop-ink shadow-[3px_3px_0_var(--ink)]' : 'bg-surface text-ink hover:bg-lilac-wash')
                }
                style={{ left: `calc(50% + ${c.pos[0] - 50}% * var(--rx))`, top: `${c.pos[1]}%`, opacity: seen ? 1 : 0, transitionDelay: seen ? '0s' : `${0.5 + n * 0.07}s` }}
              >
                {c.name}
              </button>
            ))}
          </div>
        </div>
        <ol className="mt-20 grid border-t border-ink md:grid-cols-3">
          {INTEGRATE.map(([title, body], n) => (
            <li key={title} className={'border-b border-line py-6 md:border-b-0 md:pr-8 ' + (n ? 'md:border-l md:border-line md:pl-8' : '')}>
              <span className="num font-mono text-[11.5px] text-brand">Step {n + 1}</span>
              <h3 className="serif mt-1 text-[23px] leading-tight">{title}</h3>
              <p className="mt-2 max-w-[42ch] text-[14.5px] text-ink-2">{body}</p>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}

/* ───────────────────────── Built to recover ───────────────────────── */

export function Recover() {
  const [ref, seen] = useInView<HTMLDivElement>('-25%');
  const [box, w, h] = useSize<HTMLDivElement>();
  const x = (v: number) => (v * w) / 100;
  const y = (v: number) => (v * h) / 100;
  const grow = (delay: number, len = 1.2) => ({
    strokeDashoffset: seen ? 0 : 1,
    opacity: seen ? 1 : 0,
    transition: `stroke-dashoffset ${len}s var(--ease-out-expo) ${delay}s, opacity 0.2s ${delay}s`,
  });
  const show = (delay: number) => ({
    opacity: seen ? 1 : 0,
    transform: seen ? 'none' : 'translateY(8px)',
    transition: `opacity 0.6s ${delay}s, transform 0.6s var(--ease-out-expo) ${delay}s`,
  });
  return (
    <Section>
      <div className="grid gap-x-10 gap-y-6 lg:grid-cols-12">
        <H2 className="lg:col-span-6">Built to recover.</H2>
        <p className="max-w-[46ch] self-end text-[16px] text-ink-2 lg:col-span-6">
          Tools fail in the middle of real work. Mycel handles that as two separate jobs: finish the task now, and fix
          the tool properly afterwards, with your approval.
        </p>
      </div>

      <div ref={ref} className="mt-16">
        {/* The track: a task line that breaks, detours and rejoins. */}
        <div ref={box} className="relative h-56 sm:h-64">
          {w > 0 && (
            <svg viewBox={`0 0 ${w} ${h}`} aria-hidden className="absolute inset-0 size-full">
              <path d={`M0 ${y(30)} H${x(38)}`} pathLength={1} className="hypha" style={{ strokeWidth: 2, ...grow(0, 0.8) }} />
              <path d={`M${x(38)} ${y(30)} H${x(62)}`} fill="none" stroke="var(--ember)" strokeWidth={2} strokeDasharray="3 6" style={{ opacity: seen ? 0.8 : 0, transition: 'opacity 0.4s 0.8s' }} />
              <path d={`M${x(38)} ${y(30)} C${x(45)} ${y(30)} ${x(42)} ${y(72)} ${x(50)} ${y(72)} S${x(55)} ${y(30)} ${x(62)} ${y(30)}`} pathLength={1} className="hypha" style={{ strokeWidth: 2, ...grow(1.3, 1.1) }} />
              <path d={`M${x(62)} ${y(30)} H${w}`} pathLength={1} className="hypha" style={{ strokeWidth: 2, ...grow(2.2, 0.8) }} />
            </svg>
          )}
          <div className="absolute top-[30%] left-0 hidden -translate-y-[calc(100%+0.75rem)] sm:block" style={show(0.1)}>
            <p className="font-mono text-[11px] text-muted">agent</p>
            <p className="text-[14px] font-medium">Analytics investigator</p>
          </div>
          <div className="absolute top-[30%] left-1/2 -translate-x-1/2 -translate-y-[calc(100%+0.75rem)] text-center" style={show(0.8)}>
            <p className="font-mono text-[11px] text-ember">503</p>
            <p className="text-[14px] font-medium text-ember">Analytics API unavailable.</p>
          </div>
          <div className="absolute top-[72%] left-1/2 w-max max-w-full -translate-x-1/2 translate-y-3 text-center" style={show(1.7)}>
            <span className="mx-auto mb-2 block size-3 border-2 border-ink bg-pop" />
            <p className="mx-auto max-w-[24ch] text-[14px] font-medium sm:max-w-none">An alternative authorized data source was discovered.</p>
            <p className="font-mono text-[11px] text-muted">warehouse export, same permissions</p>
          </div>
          <div className="absolute top-[30%] right-0 hidden -translate-y-[calc(100%+0.75rem)] text-right sm:block" style={show(2.6)}>
            <p className="inline-flex items-center gap-1.5 text-[14px] font-medium text-brand">
              <Check size={14} /> Task resumed successfully.
            </p>
          </div>
        </div>

        <p className="mt-20 flex items-center gap-1.5 text-[14px] font-medium text-brand sm:hidden" style={show(2.6)}>
          <Check size={14} /> Task resumed successfully.
        </p>
        <div className="mt-8 grid gap-[2px] overflow-hidden rounded-[10px] border-2 border-ink bg-ink shadow-lift sm:mt-24 md:grid-cols-2" style={show(2.9)}>
          <div className="bg-surface p-6 sm:p-8">
            <p className="font-mono text-[11px] text-muted">during the task · automatic</p>
            <h3 className="serif mt-2 text-[27px] leading-tight">Immediate recovery</h3>
            <p className="mt-3 max-w-[44ch] text-[14.5px] text-ink-2">
              The agent classifies the failure, looks for another capability it is already allowed to use, and resumes.
              It never widens its own permissions to get unstuck.
            </p>
          </div>
          <div className="bg-brand p-6 text-brand-ink sm:p-8">
            <p className="font-mono text-[11px] opacity-75">after the task · needs your approval</p>
            <h3 className="serif mt-2 text-[27px] leading-tight">Permanent repair</h3>
            <p className="mt-3 max-w-[44ch] text-[14.5px] opacity-90">
              A separate agent diagnoses the broken tool, drafts a fix and validates it in isolation. The proposal
              waits in your inbox. Nothing changes until you approve it.
            </p>
          </div>
        </div>
      </div>
    </Section>
  );
}

/* ───────────────────────── Gets better with experience ───────────────────────── */

const RUN_A = ['plan', 'query', 'fail', 'retry', 'retry', 'search', 'reroute', 'query', 'analyze', 'verify', 'deliver'];
const RUN_B = ['plan', 'skill', 'query', 'analyze', 'verify', 'deliver'];

function Run({ label, steps, note, seen }: { label: string; steps: string[]; note: string; seen: boolean }) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <p className="text-[14px] font-medium">{label}</p>
        <p className="font-mono text-[11px] text-muted">{note}</p>
      </div>
      <ol className="mt-2 flex gap-[3px]" aria-label={`${label}: ${steps.join(', ')}`}>
        {steps.map((s, n) => (
          <li
            key={n}
            className={
              'box-border h-10 overflow-hidden rounded-[4px] border-[1.5px] border-ink px-1.5 font-mono text-[10px] leading-[37px] whitespace-nowrap ' +
              (s === 'fail' || s === 'retry'
                ? 'bg-ember-wash text-ember'
                : s === 'skill'
                  ? 'bg-pop font-medium text-pop-ink'
                  : s === 'search' || s === 'reroute'
                    ? 'bg-amber-wash text-amber'
                    : 'bg-lilac-wash text-ink')
            }
            style={{ width: seen ? `${100 / RUN_A.length}%` : 0, opacity: seen ? 1 : 0, transition: `width 0.7s var(--ease-out-expo) ${n * 0.07}s, opacity 0.4s ${n * 0.07}s` }}
          >
            <span className="hidden sm:inline">{s}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

const LEARNING = [
  ['Experiential learning', 'Always on', 'What worked is kept as skills, recovery procedures and memory. Each one is validated before any agent may reuse it.'],
  ['Harness optimization', 'Proposed, then evaluated', 'Mycel suggests changes to prompts, routing and tool use, and scores every candidate against your evaluations. Regressions are rolled back.'],
  ['Model training', 'Optional, off by default', 'If you choose, accepted experience can fine-tune models you own. Your data is not used for training unless you turn this on.'],
];

export function Learn() {
  const [ref, seen] = useInView<HTMLDivElement>('-20%');
  return (
    <div className="border-y border-line bg-surface">
      <Section>
        <div className="grid gap-x-10 gap-y-12 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <H2>Gets better with experience.</H2>
            <p className="mt-6 max-w-[42ch] text-[16px] text-ink-2">
              The first time Mycel meets a problem, it works it out. After that it remembers. The same task, run again
              after the recovery became a skill:
            </p>
          </div>
          <div ref={ref} className="space-y-8 self-end lg:col-span-7">
            <Run label="First run" note="11 steps · 1 failure · 2 retries" steps={RUN_A} seen={seen} />
            <Run label="Later run, with the learned skill" note="6 steps · no failure" steps={RUN_B} seen={seen} />
            <p className="font-mono text-[10.5px] text-muted">Illustrative comparison of one task, not a benchmark.</p>
          </div>
        </div>
        <div className="mt-20 border-t border-ink">
          {LEARNING.map(([name, mode, body]) => (
            <div key={name} className="grid gap-x-10 gap-y-1 border-b border-line py-6 md:grid-cols-12">
              <h3 className="serif text-[24px] leading-tight md:col-span-4">{name}</h3>
              <p className="font-mono text-[11.5px] text-brand md:col-span-3 md:pt-2">{mode}</p>
              <p className="max-w-[56ch] text-[14.5px] text-ink-2 md:col-span-5">{body}</p>
            </div>
          ))}
        </div>
      </Section>
    </div>
  );
}

/* ───────────────────────── Autonomy with boundaries ───────────────────────── */

const BOUNDS = [
  ['Delegated permissions', 'An agent holds only what you hand it, and can pass on less, never more.'],
  ['Isolated execution', 'Code and tools run in sandboxes, separated per task and per tenant.'],
  ['Human approvals', 'Sensitive actions stop and ask. You decide which actions count as sensitive.'],
  ['Audit trails', 'Every authorization decision is written to a hash-chained log you can inspect.'],
  ['Resource budgets', 'Spending, time and agent count have ceilings that a swarm cannot raise.'],
  ['Verified agent identities', 'Each agent, including one from outside your organization, proves who it is before it acts.'],
];

const CHAIN = [
  { who: 'You', scope: 'analytics:read · crm:read · reports:write', budget: '$12.00', w: 100 },
  { who: 'Objective', scope: 'analytics:read · reports:write', budget: '$12.00', w: 78 },
  { who: 'Analytics investigator', scope: 'analytics:read', budget: '$3.00', w: 52 },
  { who: 'Query sub-agent', scope: 'analytics:read (one table)', budget: '$0.60', w: 30 },
];

export function Boundaries() {
  const [ref, seen] = useInView<HTMLDivElement>('-20%');
  return (
    <Section>
      <div className="grid gap-x-10 gap-y-14 lg:grid-cols-12">
        <div className="lg:col-span-6">
          <H2>Autonomy with boundaries.</H2>
          <p className="mt-6 max-w-[44ch] text-[16px] text-ink-2">
            You can let agents work unattended because of what they cannot do. Authority starts with you and narrows
            at every handoff.
          </p>
          <div ref={ref} className="mt-10 space-y-1.5" role="img" aria-label="Authority narrows from you, to the objective, to an agent, to its sub-agent.">
            {CHAIN.map((c, n) => (
              <div
                key={c.who}
                className={'flex h-14 items-center justify-between gap-3 overflow-hidden rounded-[6px] border-[1.5px] border-ink px-3 sm:px-4 ' + (n === 0 ? 'bg-brand text-brand-ink' : n === 1 ? 'bg-lilac text-[#111014]' : n === 2 ? 'bg-lilac-wash text-ink' : 'bg-pop text-pop-ink')}
                style={{ width: seen ? `${c.w}%` : '0%', minWidth: seen ? '15.5rem' : 0, transition: `width 1.1s var(--ease-out-expo) ${n * 0.14}s` }}
              >
                <div className="min-w-0">
                  <p className="truncate text-[13px] font-medium">{c.who}</p>
                  <p className="truncate font-mono text-[10.5px] opacity-75">{c.scope}</p>
                </div>
                <span className="num shrink-0 font-mono text-[11.5px]">{c.budget}</span>
              </div>
            ))}
            <p className="pt-2 font-mono text-[10.5px] text-muted">Each delegate receives a subset of its parent's scopes and budget.</p>
          </div>
        </div>
        <dl className="self-end border-t border-ink lg:col-span-6">
          {BOUNDS.map(([name, body]) => (
            <div key={name} className="grid gap-x-6 gap-y-1 border-b border-line py-5 sm:grid-cols-[13rem_1fr]">
              <dt className="serif text-[20px] leading-tight">{name}</dt>
              <dd className="text-[14.5px] text-ink-2">{body}</dd>
            </div>
          ))}
          <Link to="/security" className="mt-6 inline-flex items-center gap-1.5 text-[14px] font-medium text-brand underline">
            How security works <ArrowRight size={14} />
          </Link>
        </dl>
      </div>
    </Section>
  );
}
