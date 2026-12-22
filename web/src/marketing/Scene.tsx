/**
 * The living network. One scene, a pure function of `t` (0..7), used by the
 * hero (time-driven) and the scroll chapter (scroll-driven).
 *
 * Lines live in an SVG with a 100x100 stretched coordinate space; nodes are
 * HTML positioned by percentage so labels stay legible at every size.
 */

import { useSize } from '../lib/hooks';

export const STAGES = ['Objective', 'Discovery', 'Formation', 'Collaboration', 'Recovery', 'Learning', 'Delivery'] as const;

export interface Scenario {
  field: string;
  /** How the picker names it: "Watch it take on ..." */
  pick: string;
  objective: string;
  centre: string;
  /** Six tools. The first fails mid-run; the last is the alternative that replaces it. */
  tools: [string, string, string, string, string, string];
  /** Five agents, three status lines each. The first loses its tool; the last is asked for by the swarm. */
  agents: [string, [string, string, string]][];
  finding: string;
  verified: string;
  skill: string;
  report: { title: string; items: [string, string, string]; evidence: number };
  cost: number;
  budget: number;
}

export const SCENARIOS: Scenario[] = [
  {
    field: 'Engineering',
    pick: 'an outage',
    objective: "Investigate last night's checkout outage and propose a fix.",
    centre: 'Checkout outage',
    tools: ['Metrics API', 'Deploy history', 'Log search', 'GitHub', 'Pager timeline', 'Trace store'],
    agents: [
      ['Metrics analyst', ['reading error rates since 22:00', 'errors begin at 23:14', 'latency baseline confirmed']],
      ['Deploy historian', ['listing 9 deploys', 'pool size changed in the 23:10 deploy', 'rollback plan drafted']],
      ['Log analyst', ['searching 2.1M log lines', 'connections exhausted on 3 hosts', 'evidence attached']],
      ['Fix author', ['reading the pool config', 'patch and regression test written', 'branch pushed']],
      ['Independent reviewer', ['requested by the swarm', 'running the test suite', 'fix reproduced, tests pass']],
    ],
    finding: 'pool size changed in the 23:10 deploy',
    verified: 'reviewer: fix reproduced, tests pass',
    skill: 'metrics-source-fallback v1',
    report: {
      title: 'Checkout outage: cause and fix',
      items: ['Root cause: the 23:10 deploy cut the connection pool from 50 to 5.', 'A patch restores the limit and adds a config check. Tests pass.', 'Follow-up: alert on pool saturation before errors start.'],
      evidence: 19,
    },
    cost: 3.42,
    budget: 10,
  },
  {
    field: 'Finance',
    pick: 'a spend audit',
    objective: "Audit last year's vendor spend and find what we are overpaying for.",
    centre: 'Vendor spend',
    tools: ['Ledger API', 'Contract folder', 'Seat usage export', 'Card feed', 'Procurement inbox', 'Ledger backup'],
    agents: [
      ['Ledger reader', ['grouping 12 months of spend', '40 vendors make up 81% of spend', 'totals reconciled']],
      ['Contract analyst', ['reading 61 contracts', '7 contracts renewed above the agreed rate', 'clauses cited']],
      ['Usage auditor', ['comparing seats paid and used', '214 paid seats were never used', 'list by team ready']],
      ['Duplicate finder', ['matching card and invoice lines', '3 tools were bought twice', 'overlaps listed']],
      ['Independent verifier', ['requested by the swarm', 'recomputing each saving', 'all 3 savings recomputed']],
    ],
    finding: '7 contracts renewed above the agreed rate',
    verified: 'verifier: all 3 savings recomputed',
    skill: 'ledger-source-fallback v1',
    report: {
      title: 'Vendor savings workbook',
      items: ['Cancel 214 unused seats across 6 tools.', 'Renegotiate 7 contracts that renewed above the agreed rate.', 'Consolidate 3 tools bought twice by different teams.'],
      evidence: 34,
    },
    cost: 5.06,
    budget: 15,
  },
  {
    field: 'Research',
    pick: 'market research',
    objective: 'Map the market for warehouse robotics and compare the main vendors.',
    centre: 'Market map',
    tools: ['Filings API', 'Web search', 'Pricing pages', 'Review sites', 'Your CRM notes', 'Filings mirror'],
    agents: [
      ['Filings reader', ['reading 14 annual reports', '3 vendors report falling margins', 'figures sourced']],
      ['Market mapper', ['listing vendors', '23 vendors fall into 4 segments', 'map drawn']],
      ['Pricing analyst', ['collecting public pricing', 'leasing undercuts purchase at 5 vendors', 'table built']],
      ['Review reader', ['reading 1,900 public reviews', 'integration time is the top complaint', 'quotes selected']],
      ['Fact checker', ['requested by the swarm', 'checking each number against its source', 'all 62 figures sourced']],
    ],
    finding: '23 vendors fall into 4 segments',
    verified: 'fact checker: all 62 figures sourced',
    skill: 'filings-source-fallback v1',
    report: {
      title: 'Warehouse robotics: competitive analysis',
      items: ['23 vendors in 4 segments, with a comparison table.', 'Leasing now undercuts purchase at 5 vendors.', 'Buyers complain most about integration time.'],
      evidence: 62,
    },
    cost: 4.71,
    budget: 12,
  },
  {
    field: 'Markets',
    pick: 'a strategy test',
    objective: 'Evaluate a momentum strategy on mid-cap stocks and test it in paper trading.',
    centre: 'Strategy test',
    tools: ['Market data API', 'Backtest engine', 'Paper account', 'News feed', 'Risk limits', 'Market data mirror'],
    agents: [
      ['Data steward', ['loading 8 years of prices', '2 tickers have split errors', 'clean series confirmed']],
      ['Strategy evaluator', ['running 40 backtests', 'returns fade after costs above 12 bps', 'parameters fixed']],
      ['Paper trader', ['opening a paper account', '14 paper orders placed', 'fills recorded']],
      ['Risk checker', ['reading your risk limits', 'drawdown breaches the 8% limit once', 'position cap proposed']],
      ['Independent verifier', ['requested by the swarm', 'rerunning the backtests', 'results match within 0.1%']],
    ],
    finding: 'returns fade after costs above 12 bps',
    verified: 'verifier: results match within 0.1%',
    skill: 'market-data-fallback v1',
    report: {
      title: 'Momentum on mid-caps: strategy review',
      items: ['The edge holds only while trading costs stay under 12 basis points.', 'One drawdown breached your 8% limit. A position cap fixes it.', 'Paper trading stays on for 30 days. No real orders were placed.'],
      evidence: 41,
    },
    cost: 6.3,
    budget: 15,
  },
  {
    field: 'Marketing',
    pick: 'a traffic drop',
    objective: 'Investigate why our organic traffic declined, identify the causes and develop a recovery plan.',
    centre: 'Traffic decline',
    tools: ['Analytics API', 'Search Console', 'Site crawler', 'SERP data', 'CMS', 'Warehouse export'],
    agents: [
      ['Analytics investigator', ['reading 16 months of sessions', 'drop starts the week of 3 March', 'baseline confirmed']],
      ['Technical auditor', ['crawling 4,180 URLs', '312 pages lost canonical tags', 'fix list drafted']],
      ['Competitive researcher', ['comparing 40 tracked queries', 'two rivals shipped comparison pages', 'gap list ready']],
      ['Content analyst', ['scoring 220 articles', '38 articles are out of date', 'refresh order ranked']],
      ['Independent verifier', ['requested by the swarm', 'reproducing each finding', '3 of 3 causes reproduced']],
    ],
    finding: '312 pages lost canonical tags',
    verified: 'verifier: 3 of 3 causes reproduced',
    skill: 'analytics-source-fallback v1',
    report: {
      title: 'Organic traffic recovery plan',
      items: ['Restore canonical tags on 312 product pages removed in the March template change.', 'Refresh 38 outdated articles, in ranked order.', 'Publish comparison pages for the 9 queries two rivals now hold.'],
      evidence: 27,
    },
    cost: 4.18,
    budget: 12,
  },
];

const clamp = (v: number) => Math.min(1, Math.max(0, v));
const ease = (v: number) => 1 - Math.pow(1 - clamp(v), 3);
/** Progress of something that starts at `at` and takes `dur` stages. */
const prog = (t: number, at: number, dur = 0.45) => ease((t - at) / dur);

type P = [number, number];
const C: P = [50, 50];

interface NodeDef {
  id: string;
  at: number;
  pos: P;
  kind: 'agent' | 'tool';
  /** index into scenario.tools or scenario.agents */
  i: number;
  side?: 'l' | 'r';
}

const NODES: NodeDef[] = [
  { id: 't-ga', kind: 'tool', i: 0, at: 1.0, pos: [9, 13] },
  { id: 't-gsc', kind: 'tool', i: 1, at: 1.12, pos: [7, 46] },
  { id: 't-crawl', kind: 'tool', i: 2, at: 1.24, pos: [88, 11], side: 'l' },
  { id: 't-serp', kind: 'tool', i: 3, at: 1.36, pos: [93, 50], side: 'l' },
  { id: 't-cms', kind: 'tool', i: 4, at: 1.48, pos: [12, 88] },
  { id: 't-wh', kind: 'tool', i: 5, at: 4.35, pos: [5, 68] },
  { id: 'a-ana', kind: 'agent', i: 0, at: 2.0, pos: [27, 27] },
  { id: 'a-tech', kind: 'agent', i: 1, at: 2.15, pos: [70, 23], side: 'l' },
  { id: 'a-comp', kind: 'agent', i: 2, at: 2.3, pos: [76, 66], side: 'l' },
  { id: 'a-cont', kind: 'agent', i: 3, at: 2.45, pos: [29, 75] },
  { id: 'a-ver', kind: 'agent', i: 4, at: 3.55, pos: [54, 87] },
];

/** When each of an agent's three status lines appears. */
const SAY_AT: [number, number, number][] = [[2, 3, 5], [2.15, 3.2, 5], [2.3, 3.4, 5], [2.45, 3.5, 5], [3.55, 3.9, 5.4]];

const pos = (id: string): P => (id === 'c' ? C : NODES.find((n) => n.id === id)!.pos);

interface EdgeDef {
  a: string;
  b: string;
  at: number;
  bend: number;
  w?: number;
  faint?: boolean;
  /** stage range during which messages travel along the edge */
  talk?: [number, number];
  breaksAt?: number;
  recovery?: boolean;
}

const EDGES: EdgeDef[] = [
  { a: 'c', b: 't-ga', at: 1.0, bend: 6, faint: true, breaksAt: 4.0 },
  { a: 'c', b: 't-gsc', at: 1.1, bend: -5, faint: true },
  { a: 'c', b: 't-crawl', at: 1.2, bend: -6, faint: true },
  { a: 'c', b: 't-serp', at: 1.3, bend: 5, faint: true },
  { a: 'c', b: 't-cms', at: 1.4, bend: 6, faint: true },
  { a: 'c', b: 'a-ana', at: 1.95, bend: -4, w: 1.6, talk: [2.4, 6] },
  { a: 'c', b: 'a-tech', at: 2.1, bend: 4, w: 1.6, talk: [2.5, 6] },
  { a: 'c', b: 'a-comp', at: 2.25, bend: -4, w: 1.6, talk: [2.6, 6] },
  { a: 'c', b: 'a-cont', at: 2.4, bend: 4, w: 1.6, talk: [2.7, 6] },
  { a: 'a-ana', b: 'a-tech', at: 3.0, bend: -7, talk: [3.1, 6] },
  { a: 'a-tech', b: 'a-comp', at: 3.12, bend: -5, talk: [3.2, 6] },
  { a: 'a-cont', b: 'a-ana', at: 3.24, bend: -5, talk: [3.3, 6] },
  { a: 'a-comp', b: 'a-cont', at: 3.36, bend: 8, talk: [3.5, 6] },
  { a: 'a-comp', b: 'a-ver', at: 3.55, bend: -4, talk: [3.8, 6] },
  { a: 'a-cont', b: 'a-ver', at: 3.65, bend: 4, talk: [3.9, 6] },
  { a: 'a-ana', b: 't-wh', at: 4.35, bend: 7, w: 1.6, recovery: true, talk: [4.7, 6] },
];

function path(a0: P, b0: P, bend0: number, w: number, h: number) {
  const a: P = [(a0[0] * w) / 100, (a0[1] * h) / 100];
  const b: P = [(b0[0] * w) / 100, (b0[1] * h) / 100];
  const bend = (bend0 * Math.min(w, h)) / 100;
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len = Math.hypot(dx, dy) || 1;
  return `M${a[0]} ${a[1]} Q${mx - (dy / len) * bend} ${my + (dx / len) * bend} ${b[0]} ${b[1]}`;
}

function Lines({ t, motion, w, h }: { t: number; motion: boolean; w: number; h: number }) {
  if (!w) return null;
  const dim = 1 - 0.72 * prog(t, 6.05, 0.5);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} aria-hidden className="absolute inset-0 size-full" style={{ opacity: dim }}>
      {EDGES.map((e) => {
        const g = prog(t, e.at, 0.5);
        if (g <= 0) return null;
        const d = path(pos(e.a), pos(e.b), e.bend, w, h);
        const broken = e.breaksAt !== undefined && t >= e.breaksAt;
        const learned = e.recovery && t >= 5.1;
        const talking = motion && e.talk && t >= e.talk[0] && t < e.talk[1] && !broken;
        return (
          <g key={e.a + e.b}>
            <path
              d={d}
              pathLength={1}
              className="hypha"
              style={{
                strokeDashoffset: 1 - g,
                strokeDasharray: broken ? '0.025 0.035' : 1,
                strokeWidth: learned ? 4 : e.faint ? 1.25 : (e.w ?? 1) + 0.6,
                stroke: broken || (e.recovery && t < 4.85) ? 'var(--ember)' : undefined,
                opacity: broken ? 0.9 : e.faint ? 0.35 : 1,
                transition: 'stroke 0.6s, stroke-width 0.6s',
              }}
            />
            {talking && (
              <path
                d={d}
                pathLength={1}
                className="packet"
                style={{ animationDelay: `${(e.at * 7) % 2.2}s`, animationDirection: e.bend > 0 ? 'normal' : 'reverse' }}
              />
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Node({ n, t, quiet, sc }: { n: NodeDef; t: number; quiet: boolean; sc: Scenario }) {
  const g = prog(t, n.at, 0.4);
  if (g <= 0) return null;
  const failed = n.id === 't-ga' && t >= 4;
  const hurt = n.id === 'a-ana' && t >= 4 && t < 4.45;
  const fresh = n.id === 't-wh' && t < 5;
  const label = n.kind === 'tool' ? sc.tools[n.i] : sc.agents[n.i][0];
  let say = '';
  if (n.kind === 'agent') {
    SAY_AT[n.i].forEach((at, k) => {
      if (t >= at) say = sc.agents[n.i][1][k];
    });
    if (n.i === 0 && t >= 4 && t < 5) say = t < 4.45 ? `${sc.tools[0]} unavailable` : `rerouted to ${sc.tools[5].toLowerCase()}`;
  }
  const dim = 1 - 0.7 * prog(t, 6.05, 0.5);
  const left = n.side === 'l';
  return (
    <div
      className="absolute"
      style={{ left: `${n.pos[0]}%`, top: `${n.pos[1]}%`, opacity: g * dim, transform: `translate(-50%,-50%) scale(${0.6 + 0.4 * g})` }}
    >
      {n.kind === 'agent' ? (
        <span className="relative grid size-[18px] place-items-center">
          {hurt && <span className="pulse-ring absolute inset-0 rounded-full bg-ember" />}
          <span className={'size-[18px] rounded-full border-2 border-ink ' + (hurt ? 'bg-ember' : n.i === 4 ? 'bg-pop' : 'bg-brand')} />
        </span>
      ) : (
        <span className={'block size-3 border-2 border-ink ' + (failed ? 'bg-ember' : fresh ? 'bg-pop' : 'bg-surface')} />
      )}
      <div
        className={'absolute top-1/2 w-max max-w-[38vw] -translate-y-1/2 bg-[color-mix(in_srgb,var(--scene,var(--paper))_85%,transparent)] px-1 leading-tight sm:max-w-none ' + (left ? 'right-full mr-1.5 text-right' : 'left-full ml-1.5')}
      >
        {n.kind === 'agent' ? (
          <>
            <div className="text-[11.5px] font-semibold text-ink sm:text-[13.5px]">{label}</div>
            {!quiet && say && (
              <div key={say} className={'fade-in mt-0.5 hidden font-mono text-[10.5px] lg:block ' + (hurt ? 'text-ember' : 'text-muted')}>
                {say}
              </div>
            )}
          </>
        ) : (
          <div className={'font-mono text-[9.5px] sm:text-[10.5px] ' + (failed ? 'text-ember line-through' : 'text-muted')}>{label}</div>
        )}
      </div>
    </div>
  );
}

export default function Scene({ t, sc = SCENARIOS[0], motion = true, quiet = false }: { t: number; sc?: Scenario; motion?: boolean; quiet?: boolean }) {
  const typed = sc.objective.slice(0, Math.round(clamp(t / 0.7) * sc.objective.length));
  const dock = prog(t, 0.8, 0.35);
  const report = prog(t, 6.1, 0.55);
  const skill = prog(t, 5.15, 0.4) * (1 - prog(t, 6.0, 0.3));
  const [ref, w, h] = useSize<HTMLDivElement>();
  return (
    <div
      ref={ref}
      className="relative size-full select-none"
      role="img"
      aria-label={`Demonstration, stage ${Math.min(7, Math.floor(t) + 1)} of 7: ${STAGES[Math.min(6, Math.floor(t))]}. Objective: ${sc.objective} Five agents work on it, one loses its data source and reroutes, and the swarm delivers ${sc.report.title}.`}
    >
      <Lines t={t} motion={motion} w={w} h={h} />
      {NODES.map((n) => (
        <Node key={n.id} n={n} t={t} quiet={quiet} sc={sc} />
      ))}

      {/* The objective: typed into a composer, then it becomes the centre of the network. */}
      <div
        data-theme="light"
        className="absolute top-1/2 left-1/2 w-[min(78%,30rem)] rounded-[8px] border-2 border-ink bg-surface p-4 shadow-lift sm:p-5"
        style={{ opacity: 1 - dock, transform: `translate(-50%,-50%) scale(${1 - 0.25 * dock})`, visibility: dock >= 1 ? 'hidden' : 'visible' }}
      >
        <p className="serif min-h-[4.5em] text-[15px] leading-snug text-ink sm:text-[19px]">
          <span className={t < 0.7 ? 'caret' : ''}>{typed}</span>
        </p>
        <div className="mt-3 flex items-center justify-between border-t border-line pt-3 font-mono text-[10.5px] text-muted">
          <span>Autonomous · budget ${sc.budget.toFixed(2)}</span>
          <span className={'rounded-[4px] border border-ink px-2 py-1 ' + (t > 0.7 ? 'bg-brand text-brand-ink' : 'bg-pop text-pop-ink')}>Start</span>
        </div>
      </div>
      <div
        className="absolute top-1/2 left-1/2 grid place-items-center"
        style={{ opacity: dock * (1 - 0.7 * report), transform: `translate(-50%,-50%) scale(${0.7 + 0.3 * dock})` }}
      >
        <span className="rounded-[6px] border-2 border-[#111014] bg-pop px-3 py-2 text-[12.5px] font-semibold whitespace-nowrap text-pop-ink shadow-[3px_3px_0_#111014] sm:text-[15px]">{sc.centre}</span>
      </div>

      {/* A recovery that worked becomes a named, validated skill. */}
      <div
        data-theme="light"
        className="absolute top-[40%] left-[4%] rounded-[6px] border-2 border-ink bg-lilac-wash px-2.5 py-1.5 shadow-[3px_3px_0_#111014]"
        style={{ opacity: skill, transform: `translateY(${(1 - skill) * 8}px)`, visibility: skill <= 0 ? 'hidden' : 'visible' }}
      >
        <div className="font-mono text-[10px] text-muted">skill validated</div>
        <div className="text-[12px] font-medium text-ink">{sc.skill}</div>
      </div>

      {/* Delivery */}
      <div
        data-theme="light"
        className="absolute top-1/2 left-1/2 w-[min(86%,27rem)] overflow-hidden rounded-[8px] border-2 border-ink bg-surface shadow-lift"
        style={{ opacity: report, transform: `translate(-50%,-50%) translateY(${(1 - report) * 28}px)`, visibility: report <= 0 ? 'hidden' : 'visible' }}
      >
        <div className="flex items-center justify-between border-b-2 border-ink bg-pop px-4 py-2 font-mono text-[10.5px] text-pop-ink">
          <span>Deliverable · report</span>
          <span>verified</span>
        </div>
        <div className="p-4 sm:p-5">
          <p className="serif text-[19px] leading-tight sm:text-[23px]">{sc.report.title}</p>
          <ol className="mt-3 space-y-2 text-[12.5px] text-ink-2">
            {sc.report.items.map((it, k) => (
              <li key={it} className="flex gap-3 border-t border-line pt-2"><span className="num font-mono text-muted">{k + 1}</span>{it}</li>
            ))}
          </ol>
          <p className="mt-4 font-mono text-[10.5px] text-muted">{sc.report.evidence} pieces of evidence · 1 recovery · ${sc.cost.toFixed(2)} of ${sc.budget.toFixed(2)}</p>
        </div>
      </div>
    </div>
  );
}

type LogKind = 'sys' | 'agent' | 'fail' | 'heal' | 'learn' | 'done';

/** One line of the run log per moment in the scene. */
export function logFor(sc: Scenario): [number, LogKind, string][] {
  const a = sc.agents.map(([name]) => name.toLowerCase());
  return [
    [0.75, 'sys', 'objective accepted'],
    [1.05, 'sys', 'discovered 5 authorized capabilities'],
    [2.0, 'agent', `spawned ${a[0]}`],
    [2.15, 'agent', `spawned ${a[1]}`],
    [2.3, 'agent', `spawned ${a[2]}`],
    [2.45, 'agent', `spawned ${a[3]}`],
    [3.2, 'agent', `${a[1]} to all: ${sc.finding}`],
    [3.55, 'agent', `swarm requested ${/^[aeiou]/.test(a[4]) ? 'an' : 'a'} ${a[4]}`],
    [4.0, 'fail', `${sc.tools[0]} unavailable (503)`],
    [4.35, 'heal', `alternative source found: ${sc.tools[5].toLowerCase()}`],
    [4.7, 'heal', 'task resumed, repair proposed separately'],
    [5.15, 'learn', 'recovery saved as a validated skill'],
    [5.4, 'agent', sc.verified],
    [6.1, 'done', `delivered: ${sc.report.title}`],
  ];
}
