import { forceCollide, forceLink, forceManyBody, forceRadial, forceSimulation, type SimulationNodeDatum } from 'd3-force';
import { Maximize, Minus, Pause, Play, Plus, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Status } from '../components/ui';
import type { WsEvent } from '../lib/api';
import { useReducedMotion, useSize } from '../lib/hooks';
import { buildSwarm, type GEdge, type GNode, type NodeKind, type Swarm } from './swarm';

export const MODES = ['Organic', 'Hierarchy', 'Communication', 'Timeline', 'Trust'] as const;
export type Mode = (typeof MODES)[number];
type XY = { x: number; y: number };

const isWorker = (n: GNode) => n.kind === 'agent' || n.kind === 'verifier' || n.kind === 'recovery' || n.kind === 'external';

/* ───────────── layouts: each returns a target position per visible node ───────────── */

function organic(swarm: Swarm, prev: Map<string, XY>): Map<string, XY> {
  type N = SimulationNodeDatum & { id: string; kind: NodeKind };
  const ns: N[] = swarm.nodes.filter((n) => n.kind !== 'user').map((n, i) => {
    const p = prev.get(n.id) ?? prev.get(n.parent ?? '') ?? { x: Math.cos(i * 2.4) * 40, y: Math.sin(i * 2.4) * 40 };
    return { id: n.id, kind: n.kind, x: p.x + (prev.has(n.id) ? 0 : Math.cos(i * 2.4) * 12), y: p.y + (prev.has(n.id) ? 0 : Math.sin(i * 2.4) * 12), ...(n.kind === 'objective' ? { fx: 0, fy: 0 } : {}) };
  });
  const ids = new Set(ns.map((n) => n.id));
  const links = swarm.edges.filter((e) => ids.has(e.a) && ids.has(e.b)).map((e) => ({ source: e.a, target: e.b, kind: e.kind }));
  const ring = (n: N) => (n.kind === 'tool' ? 330 : n.kind === 'knowledge' ? 110 : 190);
  forceSimulation(ns)
    .force('link', forceLink(links).id((d) => (d as N).id).distance((l) => (l.kind === 'tool' ? 130 : l.kind === 'message' ? 150 : 120)).strength((l) => (l.kind === 'spawn' ? 0.5 : 0.12)))
    .force('charge', forceManyBody().strength(-650))
    .force('ring', forceRadial<N>(ring, 0, 0).strength(0.55))
    .force('collide', forceCollide(62))
    .stop()
    .tick(220);
  return new Map(ns.map((n) => [n.id, { x: (n.x ?? 0) * 1.25, y: (n.y ?? 0) * 0.82 }]));
}

function depthOf(swarm: Swarm): Map<string, number> {
  const byId = new Map(swarm.nodes.map((n) => [n.id, n]));
  const depth = new Map<string, number>();
  const d = (id: string, guard = 0): number => {
    if (depth.has(id)) return depth.get(id)!;
    const n = byId.get(id);
    const v = !n || !n.parent || guard > 12 ? 0 : d(n.parent, guard + 1) + 1;
    depth.set(id, v);
    return v;
  };
  swarm.nodes.forEach((n) => d(n.id));
  return depth;
}

/** Layered tree. `across` lays depth along x (trust) instead of y (hierarchy). */
function layered(swarm: Swarm, across: boolean): Map<string, XY> {
  const depth = depthOf(swarm);
  const out = new Map<string, XY>();
  const tree = swarm.nodes.filter((n) => n.kind !== 'tool' && n.kind !== 'knowledge');
  const max = Math.max(1, ...tree.map((n) => depth.get(n.id)!));
  for (let d = 0; d <= max; d++) {
    const row = tree.filter((n) => depth.get(n.id) === d);
    row.forEach((n, i) => {
      const along = (i - (row.length - 1) / 2) * (across ? 82 : 170);
      const level = (d - max / 2) * (across ? 230 : 130);
      out.set(n.id, across ? { x: level, y: along } : { x: along, y: level - 40 });
    });
  }
  if (!across) {
    const rest = swarm.nodes.filter((n) => n.kind === 'tool' || n.kind === 'knowledge');
    rest.forEach((n, i) => out.set(n.id, { x: (i - (rest.length - 1) / 2) * 125, y: (max / 2) * 130 + 90 }));
  }
  return out;
}

function circle(swarm: Swarm): Map<string, XY> {
  const ns = swarm.nodes.filter((n) => isWorker(n) || n.kind === 'objective');
  return new Map(ns.map((n, i) => {
    const a = (i / ns.length) * Math.PI * 2 - Math.PI / 2;
    return [n.id, { x: Math.cos(a) * 300, y: Math.sin(a) * 215 }];
  }));
}

/* ───────────── animated positions ───────────── */

function useSprung(targets: Map<string, XY>, snap: boolean): Map<string, XY> {
  const cur = useRef(new Map<string, XY>());
  const [, bump] = useState(0);
  useEffect(() => {
    for (const id of cur.current.keys()) if (!targets.has(id)) cur.current.delete(id);
    if (snap) {
      cur.current = new Map(targets);
      bump((v) => v + 1);
      return;
    }
    let raf = 0;
    const step = () => {
      let moving = false;
      for (const [id, t] of targets) {
        const c = cur.current.get(id);
        if (!c) {
          cur.current.set(id, { ...t });
          continue;
        }
        const dx = t.x - c.x;
        const dy = t.y - c.y;
        if (Math.abs(dx) + Math.abs(dy) > 0.4) {
          c.x += dx * 0.14;
          c.y += dy * 0.14;
          moving = true;
        } else {
          c.x = t.x;
          c.y = t.y;
        }
      }
      bump((v) => v + 1);
      if (moving) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [targets, snap]);
  return cur.current;
}

/* ───────────── drawing ───────────── */

function NodeGlyph({ n, selected }: { n: GNode; selected: boolean }) {
  const failed = n.status === 'failed' || n.status === 'recovering';
  const color = failed ? 'var(--ember)' : 'var(--brand)';
  const done = n.status === 'done';
  const pulse = n.status === 'active' || n.status === 'recovering';
  if (n.kind === 'objective')
    return (
      <>
        <rect x={-43} y={-13} width={92} height={32} rx={5} fill="var(--ink)" />
        <rect x={-46} y={-16} width={92} height={32} rx={5} fill={failed ? 'var(--ember)' : 'var(--pop)'} stroke="var(--ink)" strokeWidth={2} />
        <text textAnchor="middle" dy={4.5} fontSize={13} fontWeight={600} fill="var(--pop-ink)">Objective</text>
        {selected && <rect x={-52} y={-22} width={104} height={44} rx={8} fill="none" stroke="var(--brand)" strokeWidth={2} />}
      </>
    );
  if (n.kind === 'tool')
    return (
      <>
        <rect x={-6} y={-6} width={12} height={12} fill={n.status === 'failed' ? color : 'var(--surface)'} stroke="var(--ink)" strokeWidth={1.75} />
        {selected && <rect x={-11} y={-11} width={22} height={22} fill="none" stroke="var(--brand)" strokeWidth={2} />}
      </>
    );
  if (n.kind === 'knowledge')
    return (
      <>
        <rect x={-7} y={-7} width={14} height={14} transform="rotate(45)" fill="var(--pop)" stroke="var(--ink)" strokeWidth={1.75} />
        {selected && <rect x={-12} y={-12} width={24} height={24} transform="rotate(45)" fill="none" stroke="var(--brand)" strokeWidth={2} />}
      </>
    );
  return (
    <>
      {n.kind === 'external' && <rect x={-22} y={-22} width={44} height={44} rx={5} fill="var(--surface)" stroke="var(--ink)" strokeWidth={1.5} strokeDasharray="4 4" />}
      {pulse && <circle r={11} fill={color} className="pulse-ring" />}
      <circle r={11} fill={n.kind === 'user' ? 'var(--surface)' : done ? 'var(--lilac)' : color} stroke="var(--ink)" strokeWidth={1.75} />
      {n.kind === 'verifier' && <circle r={16} fill="none" stroke="var(--ink)" strokeWidth={1.5} />}
      {n.kind === 'recovery' && <circle r={16} fill="none" stroke="var(--ember)" strokeWidth={1.5} strokeDasharray="3 3" />}
      {done && <path d="M-4 0.300 l3 3 l5.500 -6" fill="none" stroke="var(--ink)" strokeWidth={2} strokeLinecap="round" />}
      {selected && <circle r={21} fill="none" stroke="var(--brand)" strokeWidth={2} />}
    </>
  );
}

function edgePath(a: XY, b: XY, bend: number) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 1;
  return `M${a.x} ${a.y} Q${(a.x + b.x) / 2 - (dy / len) * bend} ${(a.y + b.y) / 2 + (dx / len) * bend} ${b.x} ${b.y}`;
}

function Graph({ swarm, mode, selected, onSelect, live }: { swarm: Swarm; mode: Exclude<Mode, 'Timeline'>; selected: string | null; onSelect: (id: string | null) => void; live: boolean }) {
  const reduced = useReducedMotion();
  const [box, w, h] = useSize<HTMLDivElement>();
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const prev = useRef(new Map<string, XY>());
  const drag = useRef<{ x: number; y: number } | null>(null);

  const shape = swarm.nodes.map((n) => n.id).join() + '|' + swarm.edges.length;
  const targets = useMemo(() => {
    const t = mode === 'Organic' ? organic(swarm, prev.current) : mode === 'Hierarchy' ? layered(swarm, false) : mode === 'Trust' ? layered(swarm, true) : circle(swarm);
    if (mode === 'Organic') prev.current = t;
    return t;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, mode]);
  const pos = useSprung(targets, reduced);

  const fit = () => {
    if (!w || !targets.size) return;
    const xs = [...targets.values()].map((p) => p.x);
    const ys = [...targets.values()].map((p) => p.y);
    const k = Math.min(1.15, (w - Math.min(220, w * 0.3)) / (Math.max(...xs) - Math.min(...xs) + 1), (h - 110) / (Math.max(...ys) - Math.min(...ys) + 1));
    setView({ k: Math.max(0.3, k), x: (-(Math.max(...xs) + Math.min(...xs)) / 2) * k, y: (-(Math.max(...ys) + Math.min(...ys)) / 2) * k });
  };
  useEffect(fit, [w, h, mode, targets.size]); // eslint-disable-line react-hooks/exhaustive-deps

  const zoom = (f: number) => setView((v) => ({ ...v, k: Math.min(2.5, Math.max(0.3, v.k * f)) }));
  const visible = (e: GEdge) => pos.has(e.a) && pos.has(e.b) && (mode !== 'Communication' || e.kind === 'message') && (mode !== 'Trust' || e.kind === 'spawn');
  const byId = new Map(swarm.nodes.map((n) => [n.id, n]));

  return (
    <div
      ref={box}
      className="relative size-full touch-none overflow-hidden"
      onWheel={(e) => zoom(e.deltaY < 0 ? 1.1 : 0.9)}
      onPointerDown={(e) => {
        if ((e.target as Element).closest('[data-node],button')) return;
        drag.current = { x: e.clientX - view.x, y: e.clientY - view.y };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => drag.current && setView((v) => ({ ...v, x: e.clientX - drag.current!.x, y: e.clientY - drag.current!.y }))}
      onPointerUp={() => (drag.current = null)}
    >
      {w > 0 && (
        <svg width={w} height={h} role="group" aria-label={`Swarm graph, ${mode.toLowerCase()} layout, ${swarm.nodes.length} nodes`} className="block cursor-grab active:cursor-grabbing" onClick={(e) => !(e.target as Element).closest('[data-node]') && onSelect(null)}>
          <g transform={`translate(${w / 2 + view.x} ${h / 2 + view.y}) scale(${view.k})`}>
            {swarm.edges.filter(visible).map((e, i) => {
              const d = edgePath(pos.get(e.a)!, pos.get(e.b)!, e.kind === 'message' ? 26 + (i % 3) * 8 : e.kind === 'tool' ? -14 : 8);
              const recent = live && !reduced && swarm.lastSeq - e.lastSeq < 3 && !e.broken;
              const hot = selected === e.a || selected === e.b;
              return (
                <g key={e.id} opacity={selected && !hot ? 0.25 : 1}>
                  <path
                    d={d}
                    fill="none"
                    stroke={e.broken ? 'var(--ember)' : e.kind === 'message' ? 'var(--brand)' : 'var(--hypha)'}
                    strokeLinecap="round"
                    strokeWidth={e.kind === 'message' ? Math.min(4, 1.2 + e.count * 0.7) : e.kind === 'spawn' ? 2 : 1.2}
                    strokeDasharray={e.broken ? '4 5' : e.kind === 'knowledge' ? '1 5' : undefined}
                    opacity={e.kind === 'tool' && !e.broken ? 0.35 : 1}
                  />
                  {recent && <path d={d} pathLength={1} className="packet" />}
                  {mode === 'Trust' && byId.get(e.b)?.scopes.length ? (
                    <text x={(pos.get(e.a)!.x + pos.get(e.b)!.x) / 2} y={(pos.get(e.a)!.y + pos.get(e.b)!.y) / 2 - 7} textAnchor="middle" fontSize={9.5} fill="var(--muted)" fontFamily="var(--font-mono)">
                      {byId.get(e.b)!.scopes.length} scope{byId.get(e.b)!.scopes.length > 1 ? 's' : ''}
                    </text>
                  ) : null}
                </g>
              );
            })}
            {swarm.nodes.filter((n) => pos.has(n.id) && targets.has(n.id)).map((n) => {
              const p = pos.get(n.id)!;
              const sub = mode === 'Trust' ? (n.budget ? `$${n.budget.toFixed(2)} · ` : '') + (n.scopes[0] ?? '') + (n.scopes.length > 1 ? ` +${n.scopes.length - 1}` : '') : n.org ?? '';
              return (
                <g
                  key={n.id}
                  data-node
                  transform={`translate(${p.x} ${p.y})`}
                  opacity={n.status === 'sleeping' ? 0.5 : 1}
                  tabIndex={0}
                  role="button"
                  aria-pressed={selected === n.id}
                  aria-label={`${n.label}, ${n.kind}, ${n.status}`}
                  className="cursor-pointer outline-none [&:focus-visible>g>*:last-child]:opacity-100"
                  onClick={() => onSelect(n.id)}
                  onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), onSelect(n.id))}
                >
                  <g className="rise">
                    <NodeGlyph n={n} selected={selected === n.id} />
                  </g>
                  {n.kind !== 'objective' && (
                    <text y={n.kind === 'tool' ? 23 : n.kind === 'external' ? 39 : n.kind === 'verifier' || n.kind === 'recovery' ? 34 : 30} textAnchor="middle" fontSize={n.kind === 'tool' ? 11 : 13} fontFamily={n.kind === 'tool' ? 'var(--font-mono)' : undefined} fontWeight={n.kind === 'tool' ? 400 : 600} fill={n.status === 'failed' ? 'var(--ember)' : n.kind === 'tool' ? 'var(--muted)' : 'var(--ink)'} stroke="var(--paper)" strokeWidth={4} paintOrder="stroke">
                      {n.label}
                      {sub && (
                        <tspan x={0} dy={13} fontSize={9.5} fontWeight={400} fontFamily="var(--font-mono)" fill="var(--muted)">
                          {sub}
                        </tspan>
                      )}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>
      )}
      <div className="absolute right-3 bottom-3 flex border border-line-2 bg-surface">
        {([['Zoom out', Minus, () => zoom(0.8)], ['Zoom in', Plus, () => zoom(1.25)], ['Fit to view', Maximize, fit]] as const).map(([label, Icon, fn]) => (
          <button key={label} type="button" aria-label={label} title={label} onClick={fn} className="grid size-8 place-items-center text-muted hover:bg-sunk hover:text-ink">
            <Icon size={14} />
          </button>
        ))}
      </div>
    </div>
  );
}

function Timeline({ swarm, selected, onSelect }: { swarm: Swarm; selected: string | null; onSelect: (id: string) => void }) {
  const rows = swarm.nodes.filter((n) => isWorker(n) || n.kind === 'objective');
  const end = Math.max(1, swarm.lastSeq);
  const pct = (s: number) => `${(s / end) * 100}%`;
  return (
    <div className="h-full overflow-auto px-4 py-5">
      <div className="min-w-[36rem] space-y-1">
        {rows.map((n) => (
          <button key={n.id} type="button" onClick={() => onSelect(n.id)} aria-pressed={selected === n.id} className={'grid w-full grid-cols-[11rem_1fr] items-center gap-3 px-2 py-1.5 text-left hover:bg-sunk ' + (selected === n.id ? 'bg-sunk' : '')}>
            <span className="truncate text-[12.5px] font-medium">{n.label}</span>
            <span className="relative block h-5">
              <span className="absolute inset-y-[9px] right-0 left-0 bg-line" />
              <span
                className={'absolute inset-y-1 ' + (n.status === 'done' ? 'bg-lilac' : n.status === 'sleeping' ? 'bg-line-2' : 'bg-brand')}
                style={{ left: pct(n.bornSeq), right: `${100 - ((n.endSeq ?? end) / end) * 100}%`, transition: 'right 0.4s' }}
              />
              {n.calls.map((c) => (
                <span key={c.seq} title={`${c.tool}: ${c.what}`} className={'absolute top-0 h-5 w-[3px] ' + (c.ok ? 'bg-ink' : 'bg-ember')} style={{ left: pct(c.seq) }} />
              ))}
            </span>
          </button>
        ))}
        <div className="grid grid-cols-[11rem_1fr] gap-3 px-2 pt-3 font-mono text-[10.5px] text-muted">
          <span>event</span>
          <span className="flex justify-between"><span>1</span><span>{end}</span></span>
        </div>
        <p className="px-2 pt-2 text-[11.5px] text-muted">Bars span each agent's active period. Dark ticks are tool calls, red ticks are failures.</p>
      </div>
    </div>
  );
}

const Block = ({ title, children, empty }: { title: string; children: React.ReactNode; empty?: boolean }) =>
  empty ? null : (
    <section className="border-t border-line px-4 py-3">
      <h4 className="mb-1.5 text-[11.5px] text-muted">{title}</h4>
      {children}
    </section>
  );

function Inspector({ n, swarm, onClose }: { n: GNode; swarm: Swarm; onClose: () => void }) {
  const names = new Map(swarm.nodes.map((x) => [x.id, x.label]));
  const msgs = swarm.messages.filter((m) => m.from === n.id || m.to === n.id);
  return (
    <aside aria-label={`${n.label} details`} className="fade-in flex h-full w-full flex-col overflow-y-auto border-l border-line bg-surface text-[13px] md:w-80">
      <header className="flex items-start gap-3 px-4 py-3.5">
        <div className="min-w-0 grow">
          <h3 className="serif truncate text-[19px] leading-tight">{n.label}</h3>
          <p className="mt-0.5 font-mono text-[10.5px] text-muted">{n.kind}{n.org ? ` · ${n.org}` : ''}</p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close inspector" className="grid size-7 shrink-0 place-items-center text-muted hover:bg-sunk hover:text-ink">
          <X size={14} />
        </button>
      </header>
      <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
        <Status status={n.status} />
        {isWorker(n) && (
          <span className="num font-mono text-[11px] text-muted">
            ${n.cost.toFixed(2)}{n.budget ? ` of $${n.budget.toFixed(2)}` : ''} · {(n.ms / 1000).toFixed(1)}s in tools
          </span>
        )}
      </div>
      <Block title="Tasks" empty={!n.tasks.length}>
        <ul className="space-y-1">{n.tasks.map((t, i) => <li key={i}>{t}</li>)}</ul>
      </Block>
      <Block title="Findings" empty={!n.findings.length}>
        <ul className="space-y-1.5">{n.findings.map((t, i) => <li key={i} className="border-l-0 text-ink-2">{t}</li>)}</ul>
      </Block>
      <Block title="Capabilities" empty={!n.capabilities.length}>
        <p className="text-ink-2">{n.capabilities.join(', ')}</p>
      </Block>
      <Block title="Permissions delegated to it" empty={!n.scopes.length}>
        <ul className="flex flex-wrap gap-1">{n.scopes.map((s) => <li key={s} className="border border-line-2 px-1.5 py-0.5 font-mono text-[10.5px]">{s}</li>)}</ul>
      </Block>
      <Block title="Tool calls" empty={!n.calls.length}>
        <ul className="space-y-1.5">
          {n.calls.map((c) => (
            <li key={c.seq} className="flex justify-between gap-3">
              <span className={c.ok ? '' : 'text-ember'}>
                <span className="font-mono text-[11px]">{c.tool}</span>
                <span className="block text-[12px] text-muted">{c.what}</span>
              </span>
              <span className="num shrink-0 font-mono text-[10.5px] text-muted">{c.ok ? `${c.ms ? (c.ms / 1000).toFixed(1) + 's' : ''}${c.cost ? ` · $${c.cost.toFixed(2)}` : ''}` : 'failed'}</span>
            </li>
          ))}
        </ul>
      </Block>
      <Block title="Recovery history" empty={!n.recovery.length}>
        <ol className="space-y-1 text-ink-2">{n.recovery.map((r, i) => <li key={i}>{r}</li>)}</ol>
      </Block>
      <Block title="Messages" empty={!msgs.length}>
        <ul className="space-y-2">
          {msgs.map((m) => (
            <li key={m.seq}>
              <span className="font-mono text-[10.5px] text-muted">{names.get(m.from)} to {names.get(m.to)}</span>
              <span className="block text-ink-2">{m.text}</span>
            </li>
          ))}
        </ul>
      </Block>
    </aside>
  );
}

const FILTERS: [string, NodeKind[]][] = [
  ['Agents', ['agent', 'verifier', 'recovery']],
  ['External', ['external']],
  ['Tools', ['tool']],
  ['Knowledge', ['knowledge']],
];

/** Toolbar, graph, inspector and replay for one stream of events. */
export default function SwarmView({ events, live, className = '', initialMode = 'Organic' }: { events: WsEvent[]; live: boolean; className?: string; initialMode?: Mode }) {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [hidden, setHidden] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [at, setAt] = useState<number | null>(null); // null = follow the latest event
  const [playing, setPlaying] = useState(false);
  const n = at ?? events.length;

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setAt((a) => {
      const next = (a ?? 0) + 1;
      if (next >= events.length) {
        setPlaying(false);
        return null;
      }
      return next;
    }), 650);
    return () => clearInterval(t);
  }, [playing, events.length]);

  const swarm = useMemo(() => {
    const s = buildSwarm(events.slice(0, n));
    const off = new Set(FILTERS.filter(([name]) => hidden.includes(name)).flatMap(([, kinds]) => kinds));
    const nodes = s.nodes.filter((x) => !off.has(x.kind));
    const ids = new Set(nodes.map((x) => x.id));
    return { ...s, nodes, edges: s.edges.filter((e) => ids.has(e.a) && ids.has(e.b)) };
  }, [events, n, hidden]);
  const sel = swarm.nodes.find((x) => x.id === selected);

  return (
    <div className={'flex min-h-0 flex-col ' + className}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-3 py-2">
        <div role="tablist" aria-label="Layout" className="flex overflow-hidden rounded-[6px] border-[1.5px] border-ink bg-surface">
          {MODES.map((m) => (
            <button key={m} role="tab" type="button" aria-selected={m === mode} onClick={() => setMode(m)} className={'px-2.5 py-1 text-[12px] ' + (m === mode ? 'bg-brand text-brand-ink' : 'text-ink-2 hover:bg-sunk')}>
              {m}
            </button>
          ))}
        </div>
        <fieldset className="flex items-center gap-3 text-[12px] text-ink-2">
          <legend className="sr-only">Show</legend>
          {FILTERS.map(([name]) => (
            <label key={name} className="flex cursor-pointer items-center gap-1.5">
              <input type="checkbox" className="accent-[var(--brand)]" checked={!hidden.includes(name)} onChange={() => setHidden((h) => (h.includes(name) ? h.filter((x) => x !== name) : [...h, name]))} />
              {name}
            </label>
          ))}
        </fieldset>
      </div>
      <div className="relative flex min-h-0 grow">
        <div className="min-w-0 grow">
          {swarm.nodes.length <= 1 ? (
            <p className="grid h-full place-items-center text-[13px] text-muted">Waiting for the first agents to appear.</p>
          ) : mode === 'Timeline' ? (
            <Timeline swarm={swarm} selected={selected} onSelect={setSelected} />
          ) : (
            <Graph swarm={swarm} mode={mode} selected={selected} onSelect={setSelected} live={live || playing} />
          )}
        </div>
        {sel && (
          <div className="absolute inset-0 z-10 md:static md:inset-auto">
            <Inspector n={sel} swarm={swarm} onClose={() => setSelected(null)} />
          </div>
        )}
      </div>
      <div className="flex items-center gap-3 border-t border-line px-3 py-2">
        <button
          type="button"
          aria-label={playing ? 'Pause replay' : 'Replay from the start'}
          onClick={() => {
            if (!playing) setAt(0);
            setPlaying((p) => !p);
          }}
          className="grid size-7 shrink-0 place-items-center border border-line-2 text-ink-2 hover:bg-sunk"
        >
          {playing ? <Pause size={12} /> : <Play size={12} />}
        </button>
        <input
          type="range"
          aria-label="Replay position"
          min={0}
          max={events.length}
          value={n}
          onChange={(e) => {
            setPlaying(false);
            setAt(+e.target.value >= events.length ? null : +e.target.value);
          }}
          className="h-1 min-w-0 grow accent-[var(--brand)]"
        />
        <span className="num shrink-0 font-mono text-[11px] text-muted">
          {at === null ? (live ? 'live' : 'latest') : 'replay'} · event {n} of {events.length}
        </span>
      </div>
    </div>
  );
}
