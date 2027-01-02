import {
  Activity as ActivityIcon, BarChart3, Bot, CalendarClock, Check, ChevronsUpDown, Database, FilePenLine, FileText, FlaskConical, FolderKanban,
  Globe, HeartPulse, Home as HomeIcon, Inbox as InboxIcon, LayoutDashboard, ListChecks, PanelLeft, Plug, Puzzle, Search,
  Settings as SettingsIcon, ShieldCheck, Sigma, TrendingUp, UserRound, Users, type LucideIcon,
  Scale, CircleAlert, Coins, Stethoscope, Waypoints,
} from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { DemoNote, Kbd, Mark, ThemeToggle } from '../components/ui';
import { getSession, listPendingApprovals, listWorkspaces, type Session } from '../lib/api';
import { useLocalState, useRemote, useTheme } from '../lib/hooks';
import { MeCtx, OrgCtx, useMe, useOrg, useWork, type Org } from './data';
import { REQUESTS } from './demo';
import { Gate, Join } from './Gate';
import Objective from './Objective';
import { Automations, Home, Inbox, Projects, Swarms, Work } from './Pages';
import { Activity, Artifacts, Connections, Evaluations, Learning, Memory, Security, Settings, Skills, Usage } from './More';
import { Dashboard, External, Fleet, Healing } from './Ops';
import { SolveRun, Solvers } from './Solve';
import { ChangeOne, Changes } from './Changes';
import { BusinessMap, Impact } from './Business';
import { Checkup } from './Checkup';
import { ProblemOne, Problems } from './Problems';
import { FlowBuilder } from './Flow';
import { Rules } from './Rules';
import { People } from './People';
import { SolverEditor } from './Write';

type NavItem = [label: string, to: string, icon: LucideIcon, key?: string];
const NAV: [section: string, items: NavItem[]][] = [
  ['', [
    ['Home', '', HomeIcon, 'h'],
    ['Dashboard', 'dashboard', LayoutDashboard, 'd'],
    ['Inbox', 'inbox', InboxIcon, 'i'],
    ['Checkup', 'checkup', Stethoscope, '1'],
    ['Problems', 'problems', CircleAlert, 'q'],
    ['Business map', 'map', Waypoints, 'j'],
    ['Impact', 'impact', Coins, 'z'],
  ]],
  ['Work', [
    ['Work', 'work', ListChecks, 'w'],
    ['Policy changes', 'changes', FilePenLine, 'b'],
    ['Solve', 'solve', Sigma, 'o'],
    ['Projects', 'projects', FolderKanban, 'p'],
    ['Automations', 'automations', CalendarClock, 'a'],
    ['Artifacts', 'artifacts', FileText, 'f'],
  ]],
  ['Agents', [
    ['Swarms', 'swarms', Bot, 's'],
    ['Fleet', 'fleet', Users, 'l'],
    ['External agents', 'external', Globe, 'e'],
  ]],
  ['Intelligence', [
    ['Self-healing', 'healing', HeartPulse, 'r'],
    ['Skills', 'skills', Puzzle, 'k'],
    ['Memory', 'memory', Database, 'm'],
    ['Learning', 'learning', TrendingUp, 'n'],
  ]],
  ['Govern', [
    ['Connections', 'connections', Plug, 'c'],
    ['Rules', 'rules', Scale, 'x'],
    ['People', 'people', UserRound],
    ['Security', 'security', ShieldCheck, 'y'],
    ['Evaluations', 'evaluations', FlaskConical, 'v'],
    ['Usage', 'usage', BarChart3, 'u'],
    ['Activity', 'activity', ActivityIcon, 't'],
  ]],
];
const SETTINGS: NavItem = ['Settings', 'settings', SettingsIcon];
const MAIN = NAV.flatMap(([, items]) => items);
const ALL = [...MAIN, SETTINGS];

function OrgSwitcher({ collapsed }: { collapsed: boolean }) {
  const { org, setOrg } = useOrg();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);
  const orgs: [Org, string, string][] = [
    ['local', 'Local workspace', 'Data from the Mycel server on this machine'],
    ['demo', 'Demonstration', 'Sample data that shows every screen in use'],
  ];
  const name = orgs.find(([o]) => o === org)![1];
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Organization: ${name}`}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 rounded-[6px] border-[1.5px] border-ink bg-surface px-2 py-1.5 text-left hover:bg-lilac-wash"
      >
        <span className={'grid size-6 shrink-0 place-items-center rounded-[4px] border border-ink font-display text-[13px] font-bold ' + (org === 'demo' ? 'bg-pop text-pop-ink' : 'bg-brand text-brand-ink')}>
          {name[0]}
        </span>
        {!collapsed && (
          <>
            <span className="min-w-0 grow truncate text-[13px] font-semibold">{name}</span>
            <ChevronsUpDown size={13} className="shrink-0 text-muted" />
          </>
        )}
      </button>
      {open && (
        <ul role="listbox" aria-label="Organization" className="fade-in absolute top-full left-0 z-30 mt-1.5 w-64 rounded-[8px] border-[1.5px] border-ink bg-surface p-1 shadow-lift">
          {orgs.map(([o, label, about]) => (
            <li key={o} role="option" aria-selected={o === org}>
              <button
                type="button"
                onClick={() => {
                  setOrg(o);
                  setOpen(false);
                }}
                className="flex w-full items-start gap-2 rounded-[5px] px-2 py-2 text-left hover:bg-lilac-wash"
              >
                <Check size={14} className={'mt-0.5 shrink-0 ' + (o === org ? 'text-brand' : 'invisible')} />
                <span>
                  <span className="block text-[13px] font-semibold">{label}</span>
                  <span className="block text-[12px] text-muted">{about}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Sidebar({ collapsed, onNavigate }: { collapsed: boolean; onNavigate: () => void }) {
  const { org } = useOrg();
  const { role } = useMe();
  const sees = ([, to]: NavItem) => to !== 'people' || org === 'demo' || role === 'owner' || role === 'admin';
  const pending = useRemote(() => (org === 'demo' ? Promise.resolve(REQUESTS.length) : listPendingApprovals().then((a) => a.length)), org === 'demo' ? 0 : 4000, org);
  const count = pending.state === 'ready' ? pending.data : 0;
  const item = ([label, to, Icon]: (typeof ALL)[number]) => (
    <li key={label}>
      <NavLink
        to={'/app/' + to}
        end={to === ''}
        onClick={onNavigate}
        title={collapsed ? label : undefined}
        className={({ isActive }) =>
          'flex h-8 items-center gap-2.5 rounded-[6px] px-2 text-[13.5px] ' +
          (isActive ? 'bg-brand font-semibold text-brand-ink' : 'text-ink-2 hover:bg-sunk hover:text-ink')
        }
      >
        <Icon size={15} className="shrink-0" />
        {!collapsed && <span className="grow truncate">{label}</span>}
        {!collapsed && label === 'Inbox' && count > 0 && (
          <span className="num rounded-[4px] border border-ink bg-pop px-1 text-[11px] font-semibold text-pop-ink">{count}</span>
        )}
      </NavLink>
    </li>
  );
  return (
    <nav aria-label="Workspace" className={'flex h-full shrink-0 flex-col gap-3 border-r-[1.5px] border-ink bg-paper p-2.5 ' + (collapsed ? 'w-[54px]' : 'w-[228px]')}>
      <NavLink to="/" aria-label="Mycel website" className="flex h-8 items-center gap-2 px-1.5">
        <Mark size={20} className="shrink-0 text-brand" />
        {!collapsed && <span className="font-display text-[21px] leading-none font-bold tracking-[-0.02em]">mycel</span>}
      </NavLink>
      <OrgSwitcher collapsed={collapsed} />
      <div className="-mx-1 min-h-0 grow space-y-3 overflow-y-auto px-1">
        {NAV.map(([section, items]) => (
          <section key={section} aria-label={section || undefined}>
            {section && (collapsed ? <hr className="mx-2 mb-2 border-line" /> : <h2 className="mb-1 px-2 text-[11px] font-semibold text-muted">{section}</h2>)}
            <ul className="space-y-0.5">{items.filter(sees).map(item)}</ul>
          </section>
        ))}
      </div>
      <ul className="border-t border-line pt-2.5">{item(SETTINGS)}</ul>
    </nav>
  );
}

function Palette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const navigate = useNavigate();
  const { org, setOrg } = useOrg();
  const [, toggleTheme] = useTheme();
  const work = useWork();

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      setQ('');
      setActive(0);
      d.showModal();
    } else if (!open && d.open) d.close();
  }, [open]);

  const items = useMemo(() => {
    const go = (to: string) => () => navigate(to);
    const list: { label: string; hint: string; run: () => void }[] = [
      { label: 'New objective', hint: 'Action', run: go('/app?new=1') },
      ...ALL.map(([label, to]) => ({ label: `Go to ${label}`, hint: 'Navigate', run: go('/app/' + to) })),
      { label: 'Switch theme', hint: 'Action', run: toggleTheme },
      { label: org === 'demo' ? 'Switch to the local workspace' : 'Switch to the demonstration', hint: 'Organization', run: () => setOrg(org === 'demo' ? 'local' : 'demo') },
      ...(work.state === 'ready' ? work.data.filter((w) => !w.id.startsWith('auto:')).map((w) => ({ label: w.objective, hint: w.state, run: go('/app/objective/' + w.id) })) : []),
    ];
    const needle = q.trim().toLowerCase();
    return needle ? list.filter((i) => i.label.toLowerCase().includes(needle)) : list;
  }, [q, org, work, navigate, setOrg, toggleTheme]);

  const run = (i: number) => {
    items[i]?.run();
    onClose();
  };
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      aria-label="Search and commands"
      className="m-auto mt-[14vh] w-[min(36rem,calc(100vw-2rem))] rounded-[10px] border-2 border-ink bg-surface p-0 text-ink shadow-lift backdrop:bg-black/40"
    >
      <div className="flex items-center gap-2.5 border-b-[1.5px] border-ink px-4">
        <Search size={15} className="shrink-0 text-muted" />
        <input
          autoFocus
          value={q}
          role="combobox"
          aria-expanded
          aria-controls="palette-list"
          aria-activedescendant={items[active] ? `palette-${active}` : undefined}
          onChange={(e) => {
            setQ(e.target.value);
            setActive(0);
          }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') (e.preventDefault(), setActive((a) => Math.min(a + 1, items.length - 1)));
            else if (e.key === 'ArrowUp') (e.preventDefault(), setActive((a) => Math.max(a - 1, 0)));
            else if (e.key === 'Enter') run(active);
          }}
          placeholder="Search objectives, pages and actions"
          className="h-12 w-full bg-transparent text-[14.5px] outline-none placeholder:text-muted"
        />
        <Kbd>esc</Kbd>
      </div>
      <ul id="palette-list" role="listbox" className="max-h-[50vh] overflow-y-auto p-1.5">
        {items.length === 0 && <li className="px-3 py-8 text-center text-[13px] text-muted">Nothing matches "{q}".</li>}
        {items.map((it, i) => (
          <li
            key={it.label + i}
            id={`palette-${i}`}
            role="option"
            aria-selected={i === active}
            onMouseEnter={() => setActive(i)}
            onClick={() => run(i)}
            className={'flex cursor-pointer items-center justify-between gap-4 rounded-[6px] px-3 py-2 text-[13.5px] ' + (i === active ? 'bg-brand text-brand-ink' : '')}
          >
            <span className="truncate">{it.label}</span>
            <span className={'shrink-0 text-[11.5px] ' + (i === active ? 'opacity-80' : 'text-muted')}>{it.hint}</span>
          </li>
        ))}
      </ul>
    </dialog>
  );
}

const SHORTCUTS: [string, string][] = [
  ['Ctrl K', 'Search and commands'],
  ['C', 'New objective'],
  ['[', 'Collapse or expand the sidebar'],
  ['?', 'Show these shortcuts'],
  ...MAIN.filter(([, , , key]) => key).map(([label, , , key]) => [`G then ${key!.toUpperCase()}`, `Go to ${label}`] as [string, string]),
];

function ShortcutHelp({ open, onClose }: { open: boolean; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (open && d && !d.open) d.showModal();
    else if (!open && d?.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={onClose} onClick={(e) => e.target === ref.current && onClose()} aria-label="Keyboard shortcuts" className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-[10px] border-2 border-ink bg-surface p-5 text-ink shadow-lift backdrop:bg-black/40">
      <h2 className="serif text-[20px]">Keyboard shortcuts</h2>
      <dl className="mt-3 grid grid-cols-[7rem_1fr] gap-y-1.5 text-[13px]">
        {SHORTCUTS.map(([k, v]) => (
          <div key={k} className="contents">
            <dt><Kbd>{k}</Kbd></dt>
            <dd className="text-ink-2">{v}</dd>
          </div>
        ))}
      </dl>
    </dialog>
  );
}

function Shell() {
  const [collapsed, setCollapsed] = useLocalState('mycel-nav-collapsed', false);
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { org, setOrg } = useOrg();
  const title = pathname.startsWith('/app/objective') ? 'Objective' : (ALL.find(([, to]) => to && pathname.startsWith('/app/' + to))?.[0] ?? 'Home');

  useEffect(() => {
    document.title = `${title} · Mycel`;
  }, [title]);

  useEffect(() => {
    let g = 0;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPalette((p) => !p);
        return;
      }
      const el = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || document.querySelector('dialog[open]')) return;
      const k = e.key.toLowerCase();
      if (Date.now() - g < 900) {
        g = 0;
        const hit = MAIN.find(([, , , key]) => key === k);
        if (hit) navigate('/app/' + hit[1]);
        return;
      }
      if (k === 'g') g = Date.now();
      else if (k === 'c') (e.preventDefault(), navigate('/app?new=1'));
      else if (k === '[') setCollapsed(!collapsed);
      else if (e.key === '?') setHelp(true);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [navigate, collapsed, setCollapsed]);

  return (
    <div className="flex h-dvh overflow-hidden bg-paper text-[13.5px]">
      <a href="#workspace" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-brand focus:px-3 focus:py-2 focus:text-brand-ink">Skip to content</a>
      <div className="hidden md:block">
        <Sidebar collapsed={collapsed} onNavigate={() => {}} />
      </div>
      {drawer && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <Sidebar collapsed={false} onNavigate={() => setDrawer(false)} />
          <button type="button" aria-label="Close menu" className="grow bg-black/40" onClick={() => setDrawer(false)} />
        </div>
      )}
      <div className="flex min-w-0 grow flex-col">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b-[1.5px] border-ink px-3">
          <button
            type="button"
            aria-label="Toggle sidebar"
            onClick={() => (window.matchMedia('(min-width: 768px)').matches ? setCollapsed(!collapsed) : setDrawer(true))}
            className="grid size-8 place-items-center rounded-[6px] text-muted hover:bg-sunk hover:text-ink"
          >
            <PanelLeft size={16} />
          </button>
          <h1 className="serif text-[17px]">{title}</h1>
          {org === 'demo' && <span className="ml-1 hidden sm:inline"><DemoNote>Demonstration data, not live activity</DemoNote></span>}
          <button
            type="button"
            onClick={() => setPalette(true)}
            className="ml-auto flex h-8 items-center gap-2 rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 text-[12.5px] text-muted hover:bg-lilac-wash sm:w-64"
          >
            <Search size={13} />
            <span className="hidden grow text-left sm:block">Search or run a command</span>
            <Kbd>Ctrl K</Kbd>
          </button>
          <ThemeToggle />
        </header>
        {org === 'demo' && (
          <p className="flex items-center justify-between gap-3 border-b border-line bg-pop px-3 py-1 text-[12px] text-pop-ink sm:hidden">
            Demonstration data
            <button type="button" className="font-semibold underline" onClick={() => setOrg('local')}>Use local server</button>
          </p>
        )}
        <main id="workspace" className="min-h-0 grow overflow-y-auto">
          <Routes>
            <Route index element={<Home />} />
            <Route path="objective/:id" element={<Objective />} />
            <Route path="work" element={<Work />} />
            <Route path="solve" element={<Solvers />} />
            <Route path="solve/build" element={<FlowBuilder />} />
            <Route path="solve/write" element={<SolverEditor />} />
            <Route path="checkup" element={<Checkup />} />
            <Route path="map" element={<BusinessMap />} />
            <Route path="map/:id" element={<BusinessMap />} />
            <Route path="impact" element={<Impact />} />
            <Route path="problems" element={<Problems />} />
            <Route path="problems/:id" element={<ProblemOne />} />
            <Route path="changes" element={<Changes />} />
            <Route path="changes/:id" element={<ChangeOne />} />
            <Route path="solve/:id" element={<SolveRun />} />
            <Route path="projects" element={<Projects />} />
            <Route path="swarms" element={<Swarms />} />
            <Route path="automations" element={<Automations />} />
            <Route path="inbox" element={<Inbox />} />
            <Route path="artifacts" element={<Artifacts />} />
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="fleet" element={<Fleet />} />
            <Route path="external" element={<External />} />
            <Route path="healing" element={<Healing />} />
            <Route path="skills" element={<Skills />} />
            <Route path="memory" element={<Memory />} />
            <Route path="learning" element={<Learning />} />
            <Route path="knowledge" element={<Navigate to="/app/memory" replace />} />
            <Route path="connections" element={<Connections />} />
            <Route path="rules" element={<Rules />} />
            <Route path="people" element={<People />} />
            <Route path="activity" element={<Activity />} />
            <Route path="evaluations" element={<Evaluations />} />
            <Route path="security" element={<Security />} />
            <Route path="usage" element={<Usage />} />
            <Route path="settings" element={<Settings onShortcuts={() => setHelp(true)} />} />
            <Route path="*" element={<Navigate to="/app" replace />} />
          </Routes>
        </main>
      </div>
      <Palette open={palette} onClose={() => setPalette(false)} />
      <ShortcutHelp open={help} onClose={() => setHelp(false)} />
    </div>
  );
}

export default function App() {
  const [stored, setStored] = useLocalState<Org | null>('mycel-org', null);
  const [probe, setProbe] = useState<Org | null>(null);
  const [me, setMe] = useState<Session | null>(null);
  const [code, setCode] = useState(() => new URLSearchParams(location.hash.slice(1)).get('join'));
  const locked = me && !me.signed_in;
  useEffect(() => {
    getSession().then(setMe, () => setMe({ required: false, signed_in: true, role: 'owner' }));
  }, []);
  const enter = () => getSession().then(setMe);
  // First visit: use the local server if it answers, otherwise open the demonstration.
  useEffect(() => {
    if (stored || locked !== false) return;
    listWorkspaces().then(() => setProbe('local'), () => setProbe('demo'));
  }, [stored, locked]);
  const org = stored ?? probe;
  if (code && me?.required) {
    const close = () => {
      history.replaceState(null, '', location.pathname);
      setCode(null);
    };
    return <Join code={code} me={me} onOpen={() => enter().then(() => { setStored('local'); close(); })} onClose={close} />;
  }
  if (locked && org !== 'demo') return <Gate onOpen={enter} onDemo={() => setStored('demo')} />;
  if (!org || (locked === null && org !== 'demo')) return <div className="grid h-dvh place-items-center text-[13px] text-muted">Looking for a Mycel server…</div>;
  return (
    <OrgCtx.Provider value={{ org, setOrg: setStored }}>
      <MeCtx.Provider value={me ?? { required: false, signed_in: true, role: 'owner' }}><Shell key={org} /></MeCtx.Provider>
    </OrgCtx.Provider>
  );
}
