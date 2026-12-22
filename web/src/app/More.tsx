import { Download, Link2, Pencil, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Button, DemoNote, Empty, ErrorState, Kbd, Status, ThemeToggle } from '../components/ui';
import { createNote, deleteNote, forgetSkill, listAudit, listConnections, listEpisodes, listNotes, listRegistry, listSkills, listWorkspaces } from '../lib/api';
import { useLocalState, useRemote } from '../lib/hooks';
import { SCENARIOS } from '../marketing/Scene';
import { ago, useOrg, useRuns } from './data';
import { ARTIFACTS, CATEGORIES, IMPROVEMENTS, INTEGRATIONS, KNOWLEDGE, OPS, POLICIES, SESSIONS, type DemoIntegration, type KState } from './demo';
import { Page, Remote, Seg, Unavailable } from './Pages';
import SwarmView from './SwarmGraph';
import { buildSwarm, demoEvents, describe } from './swarm';

export const input = 'h-9 rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 text-[13px] outline-none placeholder:text-muted';
export const panel = 'rounded-[8px] border-[1.5px] border-ink bg-surface';
export const axis = { fontSize: 11, fill: 'var(--muted)' };
export const tip = { contentStyle: { background: 'var(--surface)', border: '1.5px solid var(--ink)', borderRadius: 6, fontSize: 12, color: 'var(--ink)' }, cursor: { fill: 'var(--lilac-wash)' } };

function download(name: string, text: string, type = 'text/plain') {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

/* ───────────────────────── Artifact Studio ───────────────────────── */

const REPORT = SCENARIOS[4].report;
const REPORT_TEXT = `# ${REPORT.title}\n\n${REPORT.items.map((it, i) => `${i + 1}. ${it}`).join('\n')}\n`;
const SHEET = [['URL', 'Sessions before', 'Sessions after', 'Change'], ['/products/atlas-desk', '4,120', '1,380', '-67%'], ['/products/orbit-chair', '3,870', '1,410', '-64%'], ['/products/lumen-lamp', '2,940', '1,020', '-65%'], ['/products/arc-shelf', '2,610', '990', '-62%'], ['/products/tide-rug', '1,980', '760', '-62%']];
const DIFF = ['  pool:', '-   max_connections: 5', '+   max_connections: 50', '+   min_connections: 5', '', '+ # refuse to start when the pool is smaller than the worker count', '+ assert pool.max_connections >= workers.count'];

/** Local workspace: every delivered result on the server is an artifact. */
function LocalArtifacts() {
  const r = useRemote(listWorkspaces, 5000, 'artifacts');
  const [id, setId] = useState('');
  return (
    <Remote r={r} label="Loading artifacts">
      {(ws) => {
        const done = ws.filter((w) => w.result);
        const a = done.find((w) => w.id === id) ?? done[0];
        if (!a) return <Page><Empty title="No artifacts yet" action={<Button to="/app">Start an objective</Button>}>When an objective finishes, what it delivers appears here.</Empty></Page>;
        return (
          <div className="grid h-full min-h-0 lg:grid-cols-[18rem_1fr]">
            <ul aria-label="Artifacts" className="max-h-52 overflow-y-auto border-b-[1.5px] border-ink p-2 lg:max-h-none lg:border-r-[1.5px] lg:border-b-0">
              {done.map((w) => (
                <li key={w.id}>
                  <button type="button" aria-current={w.id === a.id} onClick={() => setId(w.id)} className={'w-full rounded-[6px] px-3 py-2 text-left ' + (w.id === a.id ? 'bg-brand text-brand-ink' : 'hover:bg-lilac-wash')}>
                    <span className="block truncate text-[13.5px] font-semibold">{w.objective}</span>
                    <span className="text-[12px] opacity-75">Result · {ago(w.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
            <article className="min-w-0 overflow-y-auto p-5">
              <div className="flex flex-wrap items-start gap-3">
                <h2 className="serif min-w-0 grow text-[22px] leading-tight">{a.objective}</h2>
                <Button size="sm" variant="quiet" onClick={() => download(`mycel-result-${a.id.slice(0, 8)}.txt`, a.result ?? '')}><Download size={14} /> Download</Button>
                <Button size="sm" variant="quiet" to={'/app/objective/' + a.id}>Open the objective</Button>
              </div>
              <p className="mt-1 text-[12.5px] text-muted">Delivered by the local server · {a.status}</p>
              <div className={panel + ' mt-5 p-6 shadow-lift'}><p className="mx-auto max-w-[62ch] font-display text-[17px] leading-relaxed whitespace-pre-wrap">{a.result}</p></div>
              <p className="mt-4 text-[12.5px] text-muted">Editing, versions and typed previews need artifact storage the server does not have yet.</p>
            </article>
          </div>
        );
      }}
    </Remote>
  );
}

export function Artifacts() {
  const { org } = useOrg();
  const [id, setId] = useState(ARTIFACTS[0].id);
  const [side, setSide] = useState<'Sources' | 'Versions' | 'Conversation'>('Sources');
  const [editing, setEditing] = useState(false);
  const [doc, setDoc] = useState(REPORT_TEXT);
  const [edits, setEdits] = useState(0);
  const [chat, setChat] = useState<string[]>([]);
  const [msg, setMsg] = useState('');
  const [copied, setCopied] = useState(false);
  if (org === 'local') return <LocalArtifacts />;
  const a = ARTIFACTS.find((x) => x.id === id)!;
  const versions = a.id === 'traffic-plan' && edits ? [{ v: a.versions[0].v + edits, when: 'just now', by: 'You', note: 'Edited in Artifact Studio.' }, ...a.versions] : a.versions;
  const body =
    a.kind === 'Report' || a.kind === 'Document' ? (
      editing ? (
        <textarea value={doc} onChange={(e) => setDoc(e.target.value)} aria-label="Edit report" className="block min-h-[22rem] w-full resize-y bg-transparent font-mono text-[13px] leading-relaxed outline-none" />
      ) : (
        <div className="mx-auto max-w-[62ch]">
          {doc.split('\n').filter(Boolean).map((l, i) => (l.startsWith('# ') ? <h3 key={i} className="display mb-4 text-[2rem]">{l.slice(2)}</h3> : <p key={i} className="mb-3 font-display text-[17px] leading-relaxed">{l}</p>))}
        </div>
      )
    ) : a.kind === 'Spreadsheet' ? (
      <div className="overflow-x-auto"><table className="num w-full min-w-[30rem] text-left text-[13px]"><thead><tr>{SHEET[0].map((h) => <th key={h} className="border-b-[1.5px] border-ink px-2 py-1.5 font-semibold">{h}</th>)}</tr></thead><tbody>{SHEET.slice(1).map((r) => <tr key={r[0]}>{r.map((c, i) => <td key={i} className={'border-b border-line px-2 py-1.5 ' + (i === 0 ? 'font-mono text-[12px]' : '')}>{c}</td>)}</tr>)}</tbody></table><p className="mt-2 text-[12px] text-muted">5 of 312 rows shown.</p></div>
    ) : a.kind === 'Chart' ? (
      <div className="h-72" role="img" aria-label="Line chart of weekly organic sessions. Sessions hold near 42 thousand for seven weeks, then fall to about 26 thousand from week 8.">
        <ResponsiveContainer><LineChart data={SESSIONS} margin={{ left: -8, right: 8, top: 8 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="week" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" tickFormatter={(v) => `${v / 1000}k`} /><Tooltip {...tip} /><Line type="linear" dataKey="sessions" stroke="var(--brand)" strokeWidth={3} dot={{ r: 3, fill: 'var(--pop)', stroke: 'var(--ink)' }} isAnimationActive={false} /></LineChart></ResponsiveContainer>
      </div>
    ) : a.kind === 'Code' ? (
      <pre className="overflow-x-auto font-mono text-[12.5px] leading-relaxed">{DIFF.map((l, i) => <div key={i} className={l.startsWith('+') ? 'bg-lilac-wash' : l.startsWith('-') ? 'bg-ember-wash text-ember' : ''}>{l || ' '}</div>)}</pre>
    ) : (
      <ol className="grid gap-3 sm:grid-cols-2">{['Warehouse robotics: who sells what', '23 vendors, 4 segments', 'Leasing against purchase', 'What buyers complain about'].map((t, i) => <li key={t} className="flex aspect-video flex-col justify-between rounded-[6px] border-[1.5px] border-ink bg-paper p-3"><span className="num font-mono text-[10.5px] text-muted">{i + 1} / 14</span><span className="serif text-[17px] leading-tight">{t}</span></li>)}</ol>
    );
  return (
    <div className="grid h-full lg:grid-cols-[15rem_1fr_20rem]">
      <ul aria-label="Artifacts" className="flex gap-2 overflow-x-auto border-b-[1.5px] border-ink p-2 lg:block lg:space-y-1 lg:overflow-y-auto lg:border-r-[1.5px] lg:border-b-0">
        {ARTIFACTS.map((x) => (
          <li key={x.id} className="shrink-0">
            <button type="button" aria-current={x.id === id} onClick={() => { setId(x.id); setEditing(false); }} className={'w-52 rounded-[6px] px-2.5 py-2 text-left lg:w-full ' + (x.id === id ? 'bg-brand text-brand-ink' : 'hover:bg-sunk')}>
              <span className="block truncate font-semibold">{x.title}</span>
              <span className={'text-[12px] ' + (x.id === id ? 'opacity-80' : 'text-muted')}>{x.kind} · {x.updated}</span>
            </button>
          </li>
        ))}
      </ul>
      <section className="min-w-0 overflow-y-auto p-4 sm:p-6">
        <div className="flex flex-wrap items-center gap-2">
          <div className="min-w-0 grow"><h2 className="serif truncate text-[20px]">{a.title}</h2><p className="text-[12.5px] text-muted">{a.kind} from "{a.from}" · version {versions[0].v}</p></div>
          {a.kind === 'Report' && <Button variant="quiet" size="sm" onClick={() => { if (editing) setEdits((e) => e + 1); setEditing(!editing); }}><Pencil size={12} /> {editing ? 'Save as new version' : 'Edit'}</Button>}
          <Button variant="quiet" size="sm" onClick={() => (a.kind === 'Spreadsheet' ? download(a.id + '.csv', SHEET.map((r) => r.map((c) => `"${c}"`).join(',')).join('\n'), 'text/csv') : download(a.id + (a.kind === 'Code' ? '.diff' : '.md'), a.kind === 'Code' ? DIFF.join('\n') : a.kind === 'Report' ? doc : `# ${a.title}\n`))}><Download size={12} /> Download</Button>
          <Button variant="quiet" size="sm" onClick={() => navigator.clipboard?.writeText(location.href).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); })}><Link2 size={12} /> {copied ? 'Link copied' : 'Share'}</Button>
        </div>
        <div className={panel + ' mt-4 p-4 shadow-lift sm:p-8'}>{body}</div>
      </section>
      <aside className="flex min-h-64 flex-col border-t-[1.5px] border-ink lg:border-t-0 lg:border-l-[1.5px]">
        <div className="p-2"><Seg label="Artifact details" value={side} onChange={setSide} options={['Sources', 'Versions', 'Conversation']} /></div>
        <div className="min-h-0 grow overflow-y-auto px-3 pb-3">
          {side === 'Sources' && <ul className="space-y-3">{a.sources.map((s) => <li key={s.claim} className="border-t border-line pt-2.5"><p className="font-medium">{s.claim}</p><p className="mt-0.5 text-[12.5px] text-muted">{s.evidence} · {s.by}</p></li>)}</ul>}
          {side === 'Versions' && <ol className="space-y-3">{versions.map((v) => <li key={v.v} className="border-t border-line pt-2.5"><p className="font-medium">Version {v.v} <span className="font-normal text-muted">· {v.when}</span></p><p className="text-[12.5px] text-ink-2">{v.by}: {v.note}</p></li>)}</ol>}
          {side === 'Conversation' && (
            <>
              {chat.length === 0 && <p className="py-2 text-[12.5px] text-muted">Ask for changes while the artifact stays open. In the demonstration, messages are kept here and not sent to agents.</p>}
              <ul className="space-y-2">{chat.map((c, i) => <li key={i} className="rounded-[6px] bg-lilac-wash px-2.5 py-1.5">{c}</li>)}</ul>
            </>
          )}
        </div>
        {side === 'Conversation' && (
          <form className="flex gap-2 border-t border-line p-2" onSubmit={(e) => { e.preventDefault(); if (msg.trim()) setChat((c) => [...c, msg.trim()]); setMsg(''); }}>
            <label className="grow"><span className="sr-only">Message about this artifact</span><input value={msg} onChange={(e) => setMsg(e.target.value)} maxLength={500} placeholder="Shorten the summary" className={input + ' w-full'} /></label>
            <Button type="submit" disabled={!msg.trim()}>Send</Button>
          </form>
        )}
      </aside>
    </div>
  );
}

/* ───────────────────────── Knowledge ───────────────────────── */

const kTone = (s: KState) => (s === 'verified' || s === 'accepted' ? 'done' : s === 'rejected' || s === 'rolled back' ? 'failed' : 'waiting') as 'done' | 'failed' | 'waiting';

function Notes() {
  const [q, setQ] = useState('');
  const notes = useRemote(() => listNotes(q), 0, q);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [error, setError] = useState<string | null>(null);
  const act = (fn: () => Promise<unknown>) => fn().then(() => { setError(null); if (notes.state === 'ready') notes.refresh(); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  return (
    <>
      <form className={panel + ' grid gap-2 p-3 sm:grid-cols-[14rem_1fr_auto]'} onSubmit={(e) => { e.preventDefault(); if (title.trim() && content.trim()) act(() => createNote({ title: title.trim(), content: content.trim() })).then(() => { setTitle(''); setContent(''); }); }}>
        <label><span className="sr-only">Title</span><input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="Title" className={input + ' w-full'} /></label>
        <label><span className="sr-only">What agents should know</span><input value={content} onChange={(e) => setContent(e.target.value)} maxLength={4000} placeholder="What agents should know" className={input + ' w-full'} /></label>
        <Button type="submit" disabled={!title.trim() || !content.trim()}>Add</Button>
      </form>
      <label className="mt-3 block"><span className="sr-only">Search knowledge</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search knowledge" className={input + ' w-full'} /></label>
      {error && <div className="mt-3"><ErrorState error={error} /></div>}
      <div className="mt-3">
        <Remote r={notes} label="Loading knowledge">
          {(list) => list.length === 0 ? <Empty title={q ? `Nothing matches "${q}".` : 'No organizational knowledge yet.'}>Facts you add here are available to every agent in this workspace.</Empty> : (
            <ul className={panel}>{list.map((n) => (
              <li key={n.id} className="flex items-start gap-3 border-b border-line px-3 py-3 last:border-0">
                <div className="min-w-0 grow"><p className="font-semibold">{n.title}</p><p className="text-ink-2">{n.content}</p><p className="mt-0.5 text-[12px] text-muted">Added {ago(n.created_at)}</p></div>
                <Button variant="danger" size="sm" aria-label={`Delete ${n.title}`} onClick={() => window.confirm('Delete this entry?') && act(() => deleteNote(n.id))}><Trash2 size={12} /></Button>
              </li>
            ))}</ul>
          )}
        </Remote>
      </div>
    </>
  );
}

/** Local workspace: skills the server has promoted, and the one control it supports. */
function LocalSkills() {
  const skills = useRemote(listSkills, 5000);
  const [error, setError] = useState<string | null>(null);
  return (
    <Remote r={skills} label="Loading skills">
      {(list, refresh) => list.length === 0 ? (
        <Empty title="No skills learned yet" action={<Button to="/app">Start an objective</Button>}>Start an objective with "Inject a failure" turned on. When the recovery is verified, the server keeps it as a skill and reuses it on later runs.</Empty>
      ) : (
        <>
          {error && <div className="mb-3"><ErrorState error={error} /></div>}
          <ul className="space-y-3">
            {list.map((k) => (
              <li key={k.name} className={panel + ' p-3.5 ' + (k.active ? '' : 'border-dashed')}>
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h3 className="font-mono text-[14px] font-medium">{k.name}{k.version ? ` v${k.version}` : ''}</h3>
                  <Status status={k.active ? 'In memory, applied to new runs' : 'Not in memory'} tone={k.active ? 'done' : 'idle'} />
                </div>
                {k.active
                  ? <pre className="mt-2 overflow-x-auto rounded-[5px] bg-sunk p-2.5 font-mono text-[12px]">{JSON.stringify(k.steps, null, 2)}</pre>
                  : <p className="mt-1 text-ink-2">This skill was learned and then removed. The next recovered failure teaches it again.</p>}
                <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-[12.5px] text-muted">
                  {k.learned_in && <Link to={'/app/objective/' + k.learned_in} className="underline">Learned {k.promoted_at ? ago(k.promoted_at) : ''}</Link>}
                  <span>{k.reused ? `Reused ${k.reused} time${k.reused > 1 ? 's' : ''}, last ${k.last_used_at ? ago(k.last_used_at) : ''}` : 'Not reused yet'}</span>
                  {k.active && (
                    <Button variant="danger" size="sm" className="ml-auto" onClick={() => window.confirm(`Forget ${k.name}? Later runs stop using it until it is learned again.`) && forgetSkill(k.name).then(() => { setError(null); refresh(); }, (e: unknown) => setError(e instanceof Error ? e.message : String(e)))}>
                      <Trash2 size={12} /> Forget
                    </Button>
                  )}
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </Remote>
  );
}

/** Local workspace: episodic records held by the server's memory store. */
function LocalEpisodes() {
  const eps = useRemote(listEpisodes, 5000);
  return (
    <Remote r={eps} label="Loading experiences">
      {(list) => list.length === 0 ? (
        <Empty title="No experiences recorded yet" action={<Button to="/app">Start an objective</Button>}>Each finished objective leaves a record of what was done. Records are saved, so they are still here after a restart.</Empty>
      ) : (
        <>
          <ul className={panel}>
            {list.map((e, i) => (
              <li key={e.task_id + i} className="border-b border-line px-3.5 py-3 last:border-0">
                <p className="font-mono text-[12.5px]">{e.summary}</p>
                <p className="mt-1 text-[12.5px] text-muted"><Link to={'/app/objective/' + e.task_id} className="underline">{e.objective}</Link> · {ago(e.recorded_at)}</p>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[12.5px] text-muted">Records are append-only. The memory store has no edit or delete operation yet.</p>
        </>
      )}
    </Remote>
  );
}

/** Local workspace: what the server learned and reused, read from its events. */
function LocalLearning() {
  const runs = useRuns();
  return (
    <Remote r={runs} label="Loading learning history">
      {(list) => {
        const steps = list.flatMap((run) => run.events.filter((e) => e.kind.startsWith('learning.')).map((e) => ({ run, e }))).reverse();
        return steps.length === 0 ? (
          <Empty title="Nothing learned yet" action={<Button to="/app">Start an objective</Button>}>A skill is promoted after a recovery is verified. Each promotion and each reuse is listed here.</Empty>
        ) : (
          <>
            <ol className="ml-1.5 border-l-[1.5px] border-ink">
              {steps.map(({ run, e }) => {
                const promoted = e.kind === 'learning.skill_promoted';
                return (
                  <li key={run.id + e.seq} className="relative pb-5 pl-6 last:pb-0">
                    <span className={'absolute top-1 -left-[7.5px] size-3.5 rounded-full border-[1.5px] border-ink ' + (promoted ? 'bg-pop' : 'bg-brand')} />
                    <h3 className="serif text-[17px]">{describe(e, new Map()).text}</h3>
                    <p className="text-ink-2">{promoted ? 'An evaluator accepted the recovery, so it was kept as a skill.' : 'A later run applied the skill and skipped the failure.'}</p>
                    <Link to={'/app/objective/' + run.id} className="text-[12.5px] text-muted underline">{run.objective}</Link>
                  </li>
                );
              })}
            </ol>
            <p className="mt-5 max-w-[66ch] text-[12.5px] text-muted">This server promotes a skill only after an evaluation passes. Harness optimization and model training are not part of it yet.</p>
          </>
        );
      }}
    </Remote>
  );
}

function Toggle({ title, about, on, set }: { title: string; about: string; on: boolean; set: (v: boolean) => void }) {
  return (
    <label className="flex items-start gap-3 border-b border-line px-3.5 py-3 last:border-0">
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} className="mt-0.5 size-4 accent-[var(--brand)]" />
      <span><span className="font-medium">{title}</span><span className="block text-[12.5px] text-muted">{about}</span></span>
    </label>
  );
}

const SKILL_SECTIONS = ['Learned skills', 'Recovery procedures'];
const LOCAL_VIEW: Record<string, () => React.ReactNode> = {
  'Organizational knowledge': () => <Notes />,
  Experiences: () => <LocalEpisodes />,
  'Learned skills': () => <LocalSkills />,
  Improvements: () => <LocalLearning />,
};

export const Memory = () => <Knowledge label="Memory" demo={['Experiences', 'Memory', 'Organizational knowledge']} local={['Experiences', 'Organizational knowledge']} />;
export const Skills = () => <Knowledge label="Skills" demo={SKILL_SECTIONS} local={['Learned skills']} />;
export const Learning = () => <Knowledge label="Learning" demo={['Improvements', 'Optimization', 'Model training']} local={['Improvements']} />;

function Knowledge({ label, demo, local }: { label: string; demo: string[]; local: string[] }) {
  const { org } = useOrg();
  const K_TABS = org === 'local' ? local : demo;
  const [tab, setTab] = useState(K_TABS[0]);
  const [over, setOver] = useState<Record<string, KState | 'deleted'>>({});
  const [off, setOff] = useState<string[]>([]);
  const [text, setText] = useState<Record<string, string>>({});
  const [opt, setOpt] = useState({ harness: true, routing: true, auto: false, train: false });
  const tabs = K_TABS.length < 2 ? null : (
    <div role="tablist" aria-label={label + ' sections'} className="mb-5 flex gap-1 overflow-x-auto border-b-[1.5px] border-ink">
      {K_TABS.map((t) => <button key={t} role="tab" type="button" aria-selected={t === tab} onClick={() => setTab(t)} className={'-mb-[1.5px] shrink-0 rounded-t-[6px] border-[1.5px] border-b-0 px-3 py-1.5 text-[13px] font-semibold ' + (t === tab ? 'border-ink bg-surface' : 'border-transparent text-muted hover:text-ink')}>{t}</button>)}
    </div>
  );
  if (org === 'local') return <Page>{tabs}{LOCAL_VIEW[tab]()}</Page>;
  const section = KNOWLEDGE.find((k) => k.section === tab);
  const isSkill = SKILL_SECTIONS.includes(tab);
  return (
    <Page>
      {tabs}
      {section ? (
        <ul className="space-y-3">
          {section.items.filter((i) => over[i.id] !== 'deleted').map((i) => {
            const state = (over[i.id] as KState) ?? i.state;
            const disabled = off.includes(i.id);
            return (
              <li key={i.id} className={panel + ' p-3.5 ' + (state === 'unvalidated' || disabled ? 'border-dashed' : '')}>
                <div className="flex flex-wrap items-baseline justify-between gap-2"><h3 className="serif text-[17px]">{i.title}</h3><Status status={disabled ? 'Turned off' : state === 'verified' ? 'Verified' : 'Unvalidated agent observation'} tone={disabled ? 'idle' : kTone(state)} /></div>
                <p className="mt-1 text-ink-2">{text[i.id] ?? i.body}</p>
                <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-[12.5px] text-muted">
                  <span>Source: {i.source}</span>
                  <span>{i.used ? `Used in ${i.used} later task${i.used > 1 ? 's' : ''}` : 'Not used yet. Unvalidated entries are never applied automatically.'}</span>
                  <span className="ml-auto flex gap-1.5">
                    {state === 'unvalidated' && <Button variant="quiet" size="sm" onClick={() => setOver((o) => ({ ...o, [i.id]: 'verified' }))}>Approve</Button>}
                    {isSkill && <Button variant="quiet" size="sm" onClick={() => setOff((o) => (disabled ? o.filter((x) => x !== i.id) : [...o, i.id]))}>{disabled ? 'Turn on' : 'Turn off'}</Button>}
                    <Button variant="quiet" size="sm" onClick={() => { const v = window.prompt('Correct this entry', text[i.id] ?? i.body); if (v?.trim()) setText((t) => ({ ...t, [i.id]: v.trim().slice(0, 1000) })); }}>Correct</Button>
                    <Button variant="danger" size="sm" onClick={() => window.confirm('Delete this entry? Agents will stop using it.') && setOver((o) => ({ ...o, [i.id]: 'deleted' }))}>Delete</Button>
                  </span>
                </p>
              </li>
            );
          })}
        </ul>
      ) : tab === 'Optimization' ? (
        <>
          <p className="max-w-[64ch] text-ink-2">Mycel can propose changes to how agents are prompted and routed. Each proposal is scored against your evaluations first, and a change that scores worse is not released.</p>
          <div className={panel + ' mt-4'}>
            <Toggle title="Propose prompt and harness changes" about="Candidates appear under Improvements with their evaluation result." on={opt.harness} set={(v) => setOpt({ ...opt, harness: v })} />
            <Toggle title="Propose routing changes" about="For example, which tool or model an agent tries first." on={opt.routing} set={(v) => setOpt({ ...opt, routing: v })} />
            <Toggle title="Release passing changes without asking" about="Off means every accepted candidate still waits for you in the inbox." on={opt.auto} set={(v) => setOpt({ ...opt, auto: v })} />
          </div>
          <p className="mt-3 text-[12.5px] text-muted">A released change that later scores worse is rolled back automatically. <Link to="/app/evaluations" className="underline">See the evaluations</Link></p>
        </>
      ) : tab === 'Model training' ? (
        <>
          <p className="max-w-[64ch] text-ink-2">Accepted experience can be used to fine-tune models you own. This is off unless you turn it on, and your data is never used to train anyone else's model.</p>
          <div className={panel + ' mt-4'}>
            <Toggle title="Allow training on accepted experience" about="Only verified experiences and accepted skills are included. Unvalidated observations never are." on={opt.train} set={(v) => setOpt({ ...opt, train: v })} />
          </div>
          <p className="mt-3 text-[12.5px] text-muted">{opt.train ? 'Turned on for this sample. A real workspace would also ask which model and which projects.' : 'Nothing is collected for training while this is off.'}</p>
        </>
      ) : (
        <>
          <p className="max-w-[64ch] text-ink-2">Each proposed change to a skill, to routing or to the harness is evaluated before release. This is the record of what was tried and what happened to it.</p>
          <ol className="mt-5 ml-1.5 border-l-[1.5px] border-ink">
            {IMPROVEMENTS.map((i) => {
              const state = (over[i.id] as KState) ?? i.state;
              return (
                <li key={i.id} className="relative pb-6 pl-6 last:pb-0">
                  <span className={'absolute top-1 -left-[7.5px] size-3.5 rounded-full border-[1.5px] border-ink ' + (state === 'accepted' ? 'bg-brand' : state === 'candidate' ? 'bg-pop' : state === 'rejected' ? 'bg-ember' : 'bg-surface')} />
                  <p className="flex flex-wrap items-baseline gap-x-3 text-[12.5px] text-muted"><span>{i.when}</span><span>{i.kind}</span><span className="font-mono text-[11px]">{i.version}</span></p>
                  <h3 className="serif text-[17px]">{i.title}</h3>
                  <p className="text-ink-2">Validation: {i.result}.</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-2">
                    <Status status={state[0].toUpperCase() + state.slice(1)} tone={kTone(state)} />
                    {state === 'candidate' && <><Button size="sm" onClick={() => setOver((o) => ({ ...o, [i.id]: 'accepted' }))}>Accept</Button><Button variant="danger" size="sm" onClick={() => setOver((o) => ({ ...o, [i.id]: 'rejected' }))}>Reject</Button></>}
                    {state === 'accepted' && <Button variant="quiet" size="sm" onClick={() => window.confirm('Roll this change back?') && setOver((o) => ({ ...o, [i.id]: 'rolled back' }))}>Roll back</Button>}
                  </div>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </Page>
  );
}

/* ───────────────────────── Connections ───────────────────────── */

export function Connections() {
  const { org } = useOrg();
  const live = useRemote(async () => (org === 'demo' ? { conns: [], reg: [] } : { conns: await listConnections(), reg: await listRegistry() }), 0, org);
  const [q, setQ] = useState('');
  const [cat, setCat] = useState('All');
  const [open, setOpen] = useState<string | null>(null);
  const [gone, setGone] = useState<string[]>([]);
  const [test, setTest] = useState<Record<string, string>>({});
  const [added, setAdded] = useState<DemoIntegration[]>([]);
  const [url, setUrl] = useState('');
  const [addKind, setAddKind] = useState<'MCP server' | 'OpenAPI specification'>('MCP server');
  const [addError, setAddError] = useState('');

  const all: DemoIntegration[] = useMemo(() => {
    if (org === 'demo') return [...added, ...INTEGRATIONS];
    if (live.state !== 'ready') return [];
    return [
      ...live.data.conns.map((c) => ({ id: c.name, name: c.name, category: c.kind === 'model_provider' ? 'Model providers' : 'Applications', about: 'Reported by the local server.', status: c.status === 'connected' ? 'Connected' : 'Degraded', auth: 'Configured on the server', capabilities: c.kind === 'model_provider' ? ['model.generate'] : [], scopes: [] }) as DemoIntegration),
      ...live.data.reg.map((r) => ({ id: r.id, name: r.provider.split('/').pop() ?? r.id, category: 'Developer tools', about: `${r.description}. Version ${r.version}.`, status: 'Connected', auth: 'Registered in the capability registry', capabilities: [r.capability], scopes: [] }) as DemoIntegration),
    ];
  }, [org, live, added]);
  const list = all.filter((i) => (cat === 'All' || i.category === cat) && (i.name + i.about).toLowerCase().includes(q.toLowerCase()));
  const cur = all.find((i) => i.id === open);
  const status = (i: DemoIntegration) => (gone.includes(i.id) ? 'Not connected' : i.status);

  function add(e: React.FormEvent) {
    e.preventDefault();
    let parsed: URL;
    try {
      parsed = new URL(url.trim());
      if (!/^https?:$/.test(parsed.protocol)) throw new Error();
    } catch {
      return setAddError('Enter a full http or https address.');
    }
    setAddError('');
    setAdded((a) => [{ id: 'new-' + a.length, name: parsed.hostname, category: addKind === 'MCP server' ? 'MCP servers' : 'REST APIs', about: `${addKind} at ${parsed.origin}${parsed.pathname}`, status: 'Not connected', auth: 'Not set', capabilities: [], scopes: [] }, ...a]);
    setUrl('');
  }

  return (
    <div className={'grid h-full ' + (cur ? 'lg:grid-cols-[1fr_24rem]' : '')}>
      <div className={'overflow-y-auto p-4 sm:p-6 ' + (cur ? 'hidden lg:block' : '')}>
        <div className="flex flex-wrap gap-2">
          <label className="grow basis-56"><span className="sr-only">Search integrations</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search integrations" className={input + ' w-full'} /></label>
          <label><span className="sr-only">Category</span><select value={cat} onChange={(e) => setCat(e.target.value)} className={input}><option value="All">All categories</option>{CATEGORIES.map((c) => <option key={c}>{c}</option>)}</select></label>
        </div>
        <form onSubmit={add} className={panel + ' mt-4 flex flex-wrap items-center gap-2 p-3'}>
          <span className="font-semibold">Add your own</span>
          <Seg label="Kind" value={addKind} onChange={setAddKind} options={['MCP server', 'OpenAPI specification']} />
          <label className="grow basis-56"><span className="sr-only">Address</span><input value={url} onChange={(e) => setUrl(e.target.value)} maxLength={500} aria-invalid={!!addError} placeholder={addKind === 'MCP server' ? 'https://mcp.example.com/sse' : 'https://api.example.com/openapi.json'} className={input + ' w-full'} /></label>
          <Button type="submit" disabled={!url.trim() || org === 'local'}>Discover capabilities</Button>
          {addError && <p role="alert" className="w-full text-[12.5px] text-ember">{addError}</p>}
          <p className="w-full text-[12px] text-muted">{org === 'local' ? 'This server does not have a registration endpoint yet. Register providers in code with the mycel-registry crate.' : 'Discovery lists what the server can do. Nothing is usable until you set permission scopes for it.'}</p>
        </form>
        <div className="mt-5">
          {org === 'local' && live.state !== 'ready' ? <Remote r={live} label="Loading connections">{() => null}</Remote> : list.length === 0 ? <Empty title="No integrations match.">Try another search, or add your own MCP server or OpenAPI specification above.</Empty> : (
            <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
              {list.map((i) => (
                <li key={i.id}>
                  <button type="button" aria-pressed={open === i.id} onClick={() => setOpen(i.id)} className={'h-full w-full rounded-[8px] border-[1.5px] border-ink p-3 text-left ' + (open === i.id ? 'bg-lilac-wash shadow-[3px_3px_0_var(--ink)]' : 'bg-surface hover:bg-lilac-wash')}>
                    <span className="flex items-baseline justify-between gap-2"><span className="serif truncate text-[16px]">{i.name}</span><Status status={status(i)} tone={status(i) === 'Connected' ? 'active' : status(i) === 'Degraded' ? 'failed' : 'idle'} /></span>
                    <span className="mt-0.5 block text-[12.5px] text-muted">{i.category}</span>
                    <span className="mt-1.5 block text-ink-2">{i.about}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {cur && (
        <aside aria-label={`${cur.name} settings`} className="fade-in overflow-y-auto border-ink bg-surface p-4 lg:border-l-[1.5px]">
          <div className="flex items-start justify-between gap-3"><div><h2 className="serif text-[21px]">{cur.name}</h2><p className="text-[12.5px] text-muted">{cur.category}</p></div><Button variant="ghost" size="sm" onClick={() => setOpen(null)}>Close</Button></div>
          <dl className="mt-4 space-y-4">
            <div><dt className="text-[12.5px] text-muted">Health</dt><dd className="mt-1 flex flex-wrap items-center gap-2"><Status status={status(cur)} tone={status(cur) === 'Connected' ? 'active' : status(cur) === 'Degraded' ? 'failed' : 'idle'} />{status(cur) === 'Degraded' && <span className="text-ember">Returning 503 since 09:14. Agents are rerouting.</span>}</dd></div>
            <div><dt className="text-[12.5px] text-muted">Authentication</dt><dd className="mt-1">{cur.auth}</dd></div>
            <div><dt className="text-[12.5px] text-muted">Discovered: what it can do</dt><dd className="mt-1.5 flex flex-wrap gap-1">{cur.capabilities.length ? cur.capabilities.map((c) => <span key={c} className="rounded-[4px] border border-line-2 px-1.5 py-0.5 font-mono text-[11px]">{c}</span>) : <span className="text-muted">Nothing discovered yet.</span>}</dd></div>
            <div><dt className="text-[12.5px] text-muted">Authorized: what agents may use</dt><dd className="mt-1.5 flex flex-wrap gap-1">{cur.scopes.length && status(cur) !== 'Not connected' ? cur.scopes.map((c) => <span key={c} className="rounded-[4px] border border-ink bg-pop px-1.5 py-0.5 font-mono text-[11px] text-pop-ink">{c}</span>) : <span className="text-muted">No scopes granted. Agents can see this integration and cannot call it.</span>}</dd></div>
          </dl>
          <div className="mt-5 flex flex-wrap gap-2 border-t border-line pt-4">
            <Button variant="quiet" size="sm" onClick={() => { if (org === 'local') { setTest((t) => ({ ...t, [cur.id]: 'Checking' })); listConnections().then((c) => setTest((t) => ({ ...t, [cur.id]: c.some((x) => x.name === cur.name && x.status === 'connected') ? 'The server reports it connected.' : 'The server no longer reports it connected.' })), () => setTest((t) => ({ ...t, [cur.id]: 'The server did not answer.' }))); } else setTest((t) => ({ ...t, [cur.id]: status(cur) === 'Connected' ? 'Sample result: responded in 212 ms.' : status(cur) === 'Degraded' ? 'Sample result: 503 Service Unavailable.' : 'Not connected.' })); }}>Test connection</Button>
            {org === 'demo' && (gone.includes(cur.id) || cur.status === 'Not connected' ? <Button size="sm" onClick={() => setGone((g) => g.filter((x) => x !== cur.id))} disabled={cur.status === 'Not connected'}>Connect</Button> : <Button variant="danger" size="sm" onClick={() => window.confirm(`Disconnect ${cur.name}? Agents lose access immediately.`) && setGone((g) => [...g, cur.id])}>Disconnect</Button>)}
          </div>
          {test[cur.id] && <p role="status" className="mt-3 rounded-[6px] bg-lilac-wash px-2.5 py-1.5">{test[cur.id]}</p>}
          {org === 'demo' && <DemoNote className="mt-4">Sample integration</DemoNote>}
        </aside>
      )}
    </div>
  );
}

/* ───────────────────────── Usage (operations) ───────────────────────── */

function Metric({ label, value, note, to }: { label: string; value: string; note: string; to: string }) {
  return (
    <Link to={to} className="block border-t-[1.5px] border-ink py-3 hover:bg-lilac-wash">
      <span className="text-[12.5px] text-muted">{label}</span>
      <span className="num serif block text-[28px] leading-tight">{value}</span>
      <span className="text-[12.5px] text-ink-2">{note}</span>
    </Link>
  );
}

function Chart({ title, to, children, summary }: { title: string; to: string; children: React.ReactElement; summary: string }) {
  return (
    <section className={panel + ' p-3'}>
      <div className="flex items-baseline justify-between"><h3 className="serif text-[16px]">{title}</h3><Link to={to} className="text-[12px] text-brand underline">View records</Link></div>
      <div className="mt-2 h-44" role="img" aria-label={summary}><ResponsiveContainer>{children}</ResponsiveContainer></div>
    </section>
  );
}

/** Objectives per calendar day by final status, oldest first, last 14 days with activity. */
export function perDay(ws: { status: string; created_at: string }[]) {
  const days = new Map<string, { day: string; completed: number; failed: number; running: number }>();
  for (const w of [...ws].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
    const day = w.created_at.slice(5, 10);
    const d = days.get(day) ?? { day, completed: 0, failed: 0, running: 0 };
    d[w.status === 'completed' ? 'completed' : w.status === 'failed' ? 'failed' : 'running']++;
    days.set(day, d);
  }
  return [...days.values()].slice(-14);
}

export function Usage() {
  const { org } = useOrg();
  const live = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listWorkspaces()), org === 'demo' ? 0 : 5000, org);
  if (org === 'local')
    return (
      <Page>
        <Remote r={live} label="Loading usage">
          {(ws) => (
            <>
              <div className="grid gap-x-8 sm:grid-cols-3">
                <Metric label="Objectives" value={String(ws.length)} note="Since this database was created" to="/app/work" />
                <Metric label="Completed" value={String(ws.filter((w) => w.status === 'completed').length)} note={ws.length ? `${Math.round((ws.filter((w) => w.status === 'completed').length / ws.length) * 100)}% of all objectives` : 'None yet'} to="/app/work" />
                <Metric label="Failed" value={String(ws.filter((w) => w.status === 'failed').length)} note="Open one to see why" to="/app/work" />
              </div>
              {ws.length > 0 && (
                <section className={panel + ' mt-8 p-4'}>
                  <h2 className="serif text-[18px]">Objectives per day</h2>
                  <div className="mt-3 h-52" role="img" aria-label={`Bar chart of objectives started per day, ${ws.length} in total.`}>
                    <ResponsiveContainer>
                      <BarChart data={perDay(ws)} margin={{ left: -20, top: 4 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" allowDecimals={false} /><Tooltip {...tip} /><Bar dataKey="completed" stackId="a" fill="var(--brand)" stroke="var(--ink)" isAnimationActive={false} /><Bar dataKey="failed" stackId="a" fill="var(--ember)" stroke="var(--ink)" isAnimationActive={false} /><Bar dataKey="running" stackId="a" fill="var(--pop)" stroke="var(--ink)" isAnimationActive={false} /></BarChart>
                    </ResponsiveContainer>
                  </div>
                </section>
              )}
              <p className="mt-6 text-[13px] text-muted">The server does not record cost, tokens or run time yet, so those figures are left out here. The demonstration workspace shows the full dashboard with sample data.</p>
            </>
          )}
        </Remote>
      </Page>
    );
  const d = OPS.daily;
  const sum = (k: 'completed' | 'failed' | 'recovered' | 'cost') => d.reduce((a, x) => a + x[k], 0);
  const failures = sum('failed') + sum('recovered');
  return (
    <Page wide>
      <p className="text-[12.5px] text-muted">Last 7 days, compared with the 7 days before.</p>
      <div className="mt-2 grid gap-x-8 sm:grid-cols-2 lg:grid-cols-5">
        <Metric label="Active swarms" value="4" note="1 waiting for a decision" to="/app/swarms" />
        <Metric label="Tasks completed" value={String(sum('completed'))} note="12 more than the week before" to="/app/work" />
        <Metric label="Failures recovered" value={`${sum('recovered')} of ${failures}`} note={`${Math.round((sum('recovered') / failures) * 100)}% recovered without a person`} to="/app/activity" />
        <Metric label="Average run time" value="14 min" note="3 min faster" to="/app/work" />
        <Metric label="Cost" value={`$${sum('cost').toFixed(0)}`} note="$2.55 per completed task" to="/app/usage" />
      </div>
      <div className="mt-6 grid gap-4 lg:grid-cols-2">
        <Chart title="Completed and failed tasks" to="/app/work" summary="Bar chart of tasks per day. Completed tasks range from 5 to 21. Failed tasks are 0 to 2 per day.">
          <BarChart data={d} margin={{ left: -20, top: 4 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" /><Tooltip {...tip} /><Bar dataKey="completed" stackId="a" fill="var(--brand)" stroke="var(--ink)" isAnimationActive={false} /><Bar dataKey="failed" stackId="a" fill="var(--ember)" stroke="var(--ink)" isAnimationActive={false} /></BarChart>
        </Chart>
        <Chart title="Recoveries per day" to="/app/activity" summary="Bar chart of automatic recoveries per day, between 0 and 5.">
          <BarChart data={d} margin={{ left: -20, top: 4 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" allowDecimals={false} /><Tooltip {...tip} /><Bar dataKey="recovered" fill="var(--pop)" stroke="var(--ink)" isAnimationActive={false} /></BarChart>
        </Chart>
        <Chart title="Average run time, minutes" to="/app/work" summary="Line chart. Average run time falls from 17 minutes on Monday to 13 on Sunday.">
          <LineChart data={d} margin={{ left: -20, top: 4, right: 8 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" domain={[0, 20]} /><Tooltip {...tip} /><Line dataKey="minutes" stroke="var(--brand)" strokeWidth={3} dot={{ r: 3, fill: 'var(--pop)', stroke: 'var(--ink)' }} isAnimationActive={false} /></LineChart>
        </Chart>
        <Chart title="Cost per day, dollars" to="/app/usage" summary="Line chart of daily cost, from about 10 dollars at the weekend to 55 on Thursday.">
          <LineChart data={d} margin={{ left: -20, top: 4, right: 8 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="day" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" /><Tooltip {...tip} /><Line dataKey="cost" stroke="var(--ink)" strokeWidth={3} dot={{ r: 3, fill: 'var(--brand)', stroke: 'var(--ink)' }} isAnimationActive={false} /></LineChart>
        </Chart>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <section>
          <h3 className="serif border-b-[1.5px] border-ink pb-1.5 text-[16px]">Model consumption</h3>
          <table className="num w-full text-left"><thead className="text-[12px] text-muted"><tr><th className="py-1.5 font-medium">Model</th><th className="font-medium">Tokens</th><th className="font-medium">Cost</th></tr></thead><tbody>{OPS.models.map((m) => <tr key={m.model} className="border-t border-line"><td className="py-2 font-mono text-[12px]">{m.model}</td><td>{m.tokens}M</td><td>${m.cost.toFixed(2)}</td></tr>)}</tbody></table>
        </section>
        <section>
          <h3 className="serif border-b-[1.5px] border-ink pb-1.5 text-[16px]">Learning effectiveness</h3>
          <p className="mt-2 text-ink-2">Tasks that reused a learned skill finished in <b>9 min</b> on average, against <b>16 min</b> for tasks that did not.</p>
          <Link to="/app/skills" className="mt-1 inline-block text-[12.5px] text-brand underline">See the skills in use</Link>
        </section>
        <section>
          <h3 className="serif border-b-[1.5px] border-ink pb-1.5 text-[16px]">Security events</h3>
          <ul>{OPS.security.map((s) => <li key={s.when} className="border-b border-line py-2 last:border-0"><Link to="/app/security" className="hover:underline"><span className="block">{s.what}</span><span className="text-[12px] text-muted">{s.when} · {s.outcome}</span></Link></li>)}</ul>
        </section>
      </div>
    </Page>
  );
}

/* ───────────────────────── Security and governance ───────────────────────── */

const SEC_TABS = ['Trust graph', 'Identities', 'Policies', 'External trust', 'Data sharing', 'Limits', 'Audit'] as const;

function Audit() {
  const audit = useRemote(listAudit, 5000);
  return (
    <Remote r={audit} label="Loading the audit trail">
      {(rows) => rows.length === 0 ? <Empty title="The audit trail is empty.">Every authorization decision the policy engine makes is appended here in a hash-chained log.</Empty> : (
        <div className={panel + ' overflow-x-auto'}>
          <table className="w-full min-w-[46rem] text-left">
            <thead className="border-b-[1.5px] border-ink text-[12px] text-muted"><tr>{['#', 'When', 'Agent', 'Action', 'Resource', 'Decision', 'Reason'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{rows.slice(0, 200).map((e) => (
              <tr key={e.seq} className="border-b border-line last:border-0">
                <td className="num px-3 py-2 font-mono text-[11px] text-muted">{e.seq}</td><td className="px-3 py-2 whitespace-nowrap text-muted">{ago(e.timestamp)}</td>
                <td className="px-3 py-2 font-mono text-[11.5px]">{e.agent?.split('/').pop() ?? '—'}</td><td className="px-3 py-2 font-mono text-[11.5px]">{e.action ?? e.event_type}</td><td className="px-3 py-2 font-mono text-[11.5px]">{e.resource ?? '—'}</td>
                <td className="px-3 py-2">{e.decision ? <Status status={e.decision} tone={/permit|allow|approv/i.test(e.decision) ? 'done' : /deny|reject/i.test(e.decision) ? 'failed' : 'waiting'} /> : '—'}</td>
                <td className="px-3 py-2 text-[12.5px] text-ink-2">{e.reason_codes.join(', ') || e.policy || '—'}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </Remote>
  );
}

export function Security() {
  const { org } = useOrg();
  const [tab, setTab] = useState<(typeof SEC_TABS)[number]>(org === 'local' ? 'Audit' : 'Trust graph');
  const events = useMemo(() => demoEvents(SCENARIOS[4]), []);
  const swarm = useMemo(() => buildSwarm(events), [events]);
  const agents = swarm.nodes.filter((n) => ['agent', 'verifier', 'recovery', 'external'].includes(n.kind));
  const [who, setWho] = useState('a0');
  const [scope, setScope] = useState('reports:write');
  const subject = agents.find((a) => a.id === who);
  const allowed = !!subject?.scopes.includes(scope.trim());
  const rows = (items: [string, string, string][]) => <ul className={panel}>{items.map(([a, b, c]) => <li key={a} className="grid gap-x-4 border-b border-line px-3 py-3 last:border-0 sm:grid-cols-[14rem_1fr_auto]"><span className="font-semibold">{a}</span><span className="text-ink-2">{b}</span><span className="text-[12.5px] text-muted">{c}</span></li>)}</ul>;
  return (
    <div className="flex h-full flex-col">
      <div role="tablist" aria-label="Security sections" className="flex shrink-0 gap-1 overflow-x-auto border-b-[1.5px] border-ink bg-surface px-3 pt-2">
        {SEC_TABS.map((t) => <button key={t} role="tab" type="button" aria-selected={t === tab} onClick={() => setTab(t)} className={'-mb-[1.5px] shrink-0 rounded-t-[6px] border-[1.5px] border-b-0 px-3 py-1.5 text-[13px] font-semibold ' + (t === tab ? 'border-ink bg-paper' : 'border-transparent text-muted hover:text-ink')}>{t}</button>)}
      </div>
      <div className="min-h-0 grow overflow-y-auto">
        {tab === 'Audit' ? <Page wide>{org === 'local' ? <Audit /> : rows(OPS.security.map((s) => [s.when, s.what, s.outcome]))}</Page>
          : org === 'local' ? <Page><Unavailable what={tab.toLowerCase()} /></Page>
          : tab === 'Trust graph' ? (
            <div className="grid h-full lg:grid-cols-[1fr_20rem]">
              <div className="flex min-h-[26rem] flex-col"><p className="border-b border-line px-3 py-2 text-[12.5px] text-muted">Authority flows from you to the objective and on to each agent. Select an agent to inspect its effective permissions.</p><SwarmView events={events} live={false} className="grow" initialMode="Trust" /></div>
              <aside className="border-t-[1.5px] border-ink p-4 lg:border-t-0 lg:border-l-[1.5px]">
                <h3 className="serif text-[17px]">Check an authorization</h3>
                <label className="mt-3 block text-[12.5px] text-muted">Agent<select value={who} onChange={(e) => setWho(e.target.value)} className={input + ' mt-1 block w-full text-ink'}>{agents.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}</select></label>
                <label className="mt-3 block text-[12.5px] text-muted">Permission scope<input value={scope} onChange={(e) => setScope(e.target.value)} maxLength={80} className={input + ' mt-1 block w-full font-mono text-ink'} /></label>
                <div role="status" className={'mt-4 rounded-[8px] border-[1.5px] border-ink p-3 ' + (allowed ? 'bg-lilac-wash' : 'bg-ember-wash')}>
                  <p className="serif text-[17px]">{allowed ? 'Permitted' : 'Denied'}</p>
                  <p className="mt-1 text-[12.5px] text-ink-2">{allowed ? `${subject?.label} was delegated ${scope} when it was created.` : `${subject?.label} holds ${subject?.scopes.join(', ') || 'no scopes'}. ${scope || 'That scope'} was never delegated to it, and an agent cannot grant itself more.`}</p>
                </div>
                <DemoNote className="mt-3">Computed from the sample graph. A server enforces this in the policy engine.</DemoNote>
              </aside>
            </div>
          ) : (
            <Page>
              {tab === 'Identities' && rows(agents.map((a) => [a.label, `spiffe://local/agent/${a.id}${a.org ? ` · issued by ${a.org}` : ''}`, a.kind === 'external' ? 'External, verified' : 'Verified']))}
              {tab === 'Policies' && rows(POLICIES.map((p) => [p.name, p.rule, p.applies]))}
              {tab === 'External trust' && rows([['partner.example', 'May receive summaries you approve. Cannot call your tools or read shared knowledge.', 'Limited trust'], ['linkgraph.example', 'May receive search queries you approve.', 'Limited trust']])}
              {tab === 'Data sharing' && rows([['Customer records', 'Never leave the organization.', 'Blocked'], ['Search queries', 'May be shared with a verified external agent after approval.', 'Approval'], ['Published reports', 'May be shared to connected Slack channels.', 'Allowed']])}
              {tab === 'Limits' && rows([['Budget per objective', 'Default $10.00, ceiling $50.00 without an owner.', 'Enforced'], ['Agents per swarm', 'At most 12 at once, 3 levels of delegation.', 'Enforced'], ['Tenant isolation', 'Each organization has its own registry, memory and audit log.', 'Enforced']])}
            </Page>
          )}
      </div>
    </div>
  );
}

/* ───────────────────────── Evaluations ───────────────────────── */

const EVALS = [{ v: 'h9', score: 0.74 }, { v: 'h10', score: 0.79 }, { v: 'h11', score: 0.81 }, { v: 'h12', score: 0.77 }, { v: 'h13', score: 0.88 }];
const SUITES: [string, number, string, string][] = [['Research with sources', 14, '13 of 14 passed', 'One report cited a page that had moved.'], ['Incident investigation', 10, '9 of 10 passed', 'One run stopped at its budget ceiling.'], ['Spreadsheet audits', 9, '8 of 9 passed', 'One total was off by a rounding step.'], ['Recovery from tool failure', 7, '7 of 7 passed', 'All reroutes stayed inside delegated scopes.']];

export function Evaluations() {
  const { org } = useOrg();
  if (org === 'local') return <Page><Unavailable what="evaluations" /></Page>;
  return (
    <Page>
      <p className="max-w-[64ch] text-ink-2">Before a change to the harness is released, it runs against 40 recorded tasks. A lower score means the change is rejected or rolled back.</p>
      <section className={panel + ' mt-5 p-3'}>
        <h3 className="serif text-[16px]">Score by harness version</h3>
        <div className="mt-2 h-56" role="img" aria-label="Line chart of evaluation score by harness version: h9 0.74, h10 0.79, h11 0.81, h12 0.77, h13 0.88.">
          <ResponsiveContainer><LineChart data={EVALS} margin={{ left: -16, top: 8, right: 12 }}><CartesianGrid stroke="var(--line)" vertical={false} /><XAxis dataKey="v" tick={axis} stroke="var(--ink)" /><YAxis tick={axis} stroke="var(--ink)" domain={[0.6, 1]} /><Tooltip {...tip} /><Line dataKey="score" stroke="var(--brand)" strokeWidth={3} dot={{ r: 4, fill: 'var(--pop)', stroke: 'var(--ink)' }} isAnimationActive={false} /></LineChart></ResponsiveContainer>
        </div>
        <p className="text-[12.5px] text-muted">h12 scored lower and was rolled back to h11. <Link to="/app/knowledge" className="text-brand underline">See every change</Link></p>
      </section>
      <h3 className="serif mt-8 border-b-[1.5px] border-ink pb-1.5 text-[18px]">Suites on h13</h3>
      <ul>{SUITES.map(([name, n, result, note]) => <li key={name} className="grid gap-x-4 border-b border-line py-3 sm:grid-cols-[16rem_9rem_1fr]"><span className="font-semibold">{name}<span className="block text-[12px] font-normal text-muted">{n} tasks</span></span><span className="num">{result}</span><span className="text-ink-2">{note}</span></li>)}</ul>
    </Page>
  );
}

/* ───────────────────────── Activity ───────────────────────── */

export function Activity() {
  const { org } = useOrg();
  const audit = useRemote(() => (org === 'demo' ? Promise.resolve([]) : listAudit()), org === 'demo' ? 0 : 5000, org);
  const demo = useMemo(() => {
    const ev = demoEvents(SCENARIOS[4]);
    const labels = new Map(buildSwarm(ev).nodes.map((n) => [n.id, n.label]));
    return ev.map((e) => ({ ...describe(e, labels), seq: e.seq })).reverse();
  }, []);
  if (org === 'demo')
    return (
      <Page>
        <ol className={panel}>{demo.map((d) => <li key={d.seq} className={'flex gap-3 border-b border-line px-3 py-2 last:border-0 ' + (d.tone === 'fail' ? 'text-ember' : '')}><span className="num w-6 shrink-0 text-right font-mono text-[11px] text-muted">{d.seq}</span><span className="grow">{d.text}</span><Link to="/app/objective/demo" className="shrink-0 text-[12px] text-brand underline">Traffic decline</Link></li>)}</ol>
      </Page>
    );
  return (
    <Page>
      <Remote r={audit} label="Loading activity">
        {(rows) => rows.length === 0 ? <Empty title="No activity yet." action={<Button to="/app?new=1">Start an objective</Button>}>Decisions and actions from every objective are listed here as they happen.</Empty> : (
          <ol className={panel}>{rows.slice(0, 200).map((e) => <li key={e.seq} className="flex flex-wrap gap-x-3 border-b border-line px-3 py-2 last:border-0"><span className="w-20 shrink-0 text-[12px] text-muted">{ago(e.timestamp)}</span><span className="grow">{e.agent?.split('/').pop() ?? 'System'} {e.decision ? `was ${/permit|allow/i.test(e.decision) ? 'permitted' : e.decision} to` : 'recorded'} <span className="font-mono text-[12px]">{e.action ?? e.event_type}</span>{e.resource ? ` on ${e.resource}` : ''}</span></li>)}</ol>
        )}
      </Remote>
    </Page>
  );
}

/* ───────────────────────── Settings ───────────────────────── */

const Row = ({ title, about, children }: { title: string; about: string; children: React.ReactNode }) => (
  <div className="grid gap-x-6 gap-y-2 border-b border-line py-4 sm:grid-cols-[1fr_auto] sm:items-center"><div><h3 className="font-semibold">{title}</h3><p className="text-[12.5px] text-muted">{about}</p></div><div>{children}</div></div>
);

export function Settings({ onShortcuts }: { onShortcuts: () => void }) {
  const { org, setOrg } = useOrg();
  const server = useRemote(listConnections, 10000);
  const [mode, setMode] = useLocalState<string>('mycel-mode', 'Collaborate');
  const [budget, setBudget] = useLocalState('mycel-budget', 10);
  return (
    <Page>
      <div className="border-t-[1.5px] border-ink">
        <Row title="Mycel server" about="The application talks to the server at /api on this origin.">
          <Status status={server.state === 'ready' ? `Connected · model: ${server.data[0]?.name ?? 'none'}` : server.state === 'error' ? 'Not reachable' : 'Checking'} tone={server.state === 'ready' ? 'active' : server.state === 'error' ? 'failed' : 'idle'} />
        </Row>
        <Row title="Workspace" about="Switch between your local server and the demonstration data."><Seg label="Workspace" value={org} onChange={setOrg} options={[['local', 'Local'], ['demo', 'Demonstration']]} /></Row>
        <Row title="Sign-in" about="This open-source server runs for a single trusted user on this machine and has no accounts. Put it behind your own identity provider before exposing it to a network."><Status status="No accounts" tone="idle" /></Row>
        <Row title="Theme" about="Light or dark. Your choice is remembered in this browser."><ThemeToggle className="border-[1.5px] border-ink bg-surface" /></Row>
        <Row title="Default execution mode" about="Used when you start a new objective."><Seg label="Default execution mode" value={mode} onChange={setMode} options={['Assist', 'Collaborate', 'Autonomous']} /></Row>
        <Row title="Default budget" about="A starting value for the composer.">
          <label className="flex items-center gap-1">$<input type="number" min={1} max={500} value={budget} onChange={(e) => setBudget(Math.min(500, Math.max(1, +e.target.value || 1)))} aria-label="Default budget in dollars" className={input + ' num w-20'} /></label>
        </Row>
        <Row title="Keyboard shortcuts" about="Press ? anywhere to see them."><Button variant="quiet" size="sm" onClick={onShortcuts}>Show shortcuts <Kbd>?</Kbd></Button></Row>
      </div>
    </Page>
  );
}
