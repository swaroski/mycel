/** Policy changes: a client's email on one side, the insurer's filled-in form on the other, and a person in between. */
import { Check, FileUp, Mail, Trash2, TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button, DemoNote, Empty, Loading, Status, type Tone } from '../components/ui';
import {
  actOnChange, createChange, forgetCorrection, getChange, listChanges, listCorrections, listPolicies, setCorrection, setPolicies,
  type AgencyPolicy, type ChangeAct, type ChangeDesk, type ChangeKind, type ChangeStatus, type Letter, type PolicyChange, type ValueFrom,
} from '../lib/api';
import { useLocalState, useRemote } from '../lib/hooks';
import recorded from './changes.recorded.json';
import { parseCsv } from './csv';
import { ago, useOrg } from './data';
import { Page, Remote } from './Pages';
import { input } from './SolveFields';

const DEMO = recorded as unknown as { desk: ChangeDesk; changes: PolicyChange[] };
const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const card = 'rounded-[10px] border-2 border-ink bg-surface';
/** A field that still has to be filled in. */
const wanted = input.replace('bg-surface', 'bg-pop text-pop-ink');
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const STATES: Record<ChangeStatus, [short: string, tone: Tone]> = {
  reading: ['Reading the email', 'active'],
  question: ['Needs an answer', 'waiting'],
  filling: ['Filling in the form', 'active'],
  code: ['Needs a code', 'waiting'],
  waiting: ['Ready for approval', 'waiting'],
  approved: ['Submitting', 'active'],
  submitting: ['Submitting', 'active'],
  unclear: ['Check the insurer’s site', 'failed'],
  done: ['Confirmed', 'done'],
  stopped: ['Stopped', 'failed'],
  dropped: ['Dropped', 'idle'],
};
const BUSY: ChangeStatus[] = ['reading', 'filling', 'approved', 'submitting'];
const YOURS: ChangeStatus[] = ['question', 'code', 'waiting', 'unclear', 'stopped'];

const SAMPLE = `---------- Forwarded message ---------
From: Tom Bell <office@bellfarm.example>
Subject: New truck

Hi there,

Bell Farm Co-op bought a 2024 Ford F-150 pickup yesterday. The VIN is 1M8GDM9AXKP042788 and it is kept at 12 Mill Road, Salem, OR 97301. We would like a $500 collision deductible.

Please add it from January 15, 2027.

Thanks,
Tom`;

function Problem({ text }: { text: string }) {
  return <p role="alert" className="border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{text}</p>;
}

/** Who is at the keyboard. Kept in this browser. */
function useMe(staff: string[]): [string, (name: string) => void] {
  const [saved, save] = useLocalState('mycel-staff-name', '');
  return [staff.includes(saved) ? saved : staff.length === 1 ? staff[0] : '', save];
}

function Me({ staff, me, onChange }: { staff: string[]; me: string; onChange: (name: string) => void }) {
  if (staff.length === 1) return null;
  return (
    <label className="flex items-center gap-2 text-[13px]">
      <span className="font-semibold">You are</span>
      <select value={me} onChange={(e) => onChange(e.target.value)} className={me ? input : wanted}>
        <option value="" disabled>Choose your name</option>
        {staff.map((name) => <option key={name}>{name}</option>)}
      </select>
    </label>
  );
}

/* ───────────────────────── All of them ───────────────────────── */

export function Changes() {
  const { org } = useOrg();
  const desk = useRemote(() => (org === 'demo' ? Promise.resolve(DEMO.desk) : listChanges()), org === 'demo' ? 0 : 2500, org);
  return (
    <Page>
      <h2 className="display mt-4 text-[clamp(1.9rem,4.5vw,2.9rem)] sm:mt-8">Forward it, approve it, <em>done</em></h2>
      <p className="mt-3 max-w-[62ch] text-[14.5px] text-ink-2">
        Send in what a client asked for. Mycel fills in the insurer’s form and shows you every value beside the client’s own words. Nothing is submitted until you approve it.
      </p>
      <div className="mt-8 pb-10">
        <Remote r={desk} label="Opening the desk">{(d) => (d.on ? <Desk desk={d} demo={org === 'demo'} /> : <Off />)}</Remote>
      </div>
    </Page>
  );
}

function Off() {
  const code = 'font-mono text-[12px]';
  return (
    <Empty title="Policy changes are not set up on this server.">
      Set <code className={code}>MYCEL_PRACTICE=1</code> and start the server again to try it with a made-up insurer. For real work, name your staff in <code className={code}>MYCEL_STAFF</code> and your insurers in <code className={code}>MYCEL_INSURERS</code>.
    </Empty>
  );
}

function Desk({ desk, demo }: { desk: ChangeDesk; demo: boolean }) {
  const [me, setMe] = useMe(desk.staff);
  const groups: [string, ChangeDesk['changes']][] = [
    ['Waiting for you', desk.changes.filter((c) => YOURS.includes(c.status))],
    ['Being worked on', desk.changes.filter((c) => BUSY.includes(c.status))],
    ['Finished', desk.changes.filter((c) => !YOURS.includes(c.status) && !BUSY.includes(c.status))],
  ];
  return (
    <>
      {demo ? <DemoNote>Real runs against the made-up insurer, recorded on 2026-12-29</DemoNote> : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-x-6 gap-y-2">
            <Me staff={desk.staff} me={me} onChange={setMe} />
            {desk.address && <p className="text-[13px] text-ink-2">Or forward the email to <b className="font-semibold text-ink">{desk.address}</b>.</p>}
          </div>
          {!desk.browser && <div className="mb-3"><Problem text="This server has no browser, so it cannot fill in forms. Install Chromium on it, or name one in MYCEL_BROWSER." /></div>}
          <Send desk={desk} me={me} />
        </>
      )}
      {groups.map(([name, list]) => list.length > 0 && (
        <section key={name} className="mt-10">
          <h3 className={heading}>{name}</h3>
          <ul>
            {list.map((c) => (
              <li key={c.id} className="border-b border-line">
                <Link to={'/app/changes/' + c.id} className="flex flex-wrap items-center gap-x-4 gap-y-0.5 py-3 hover:text-brand">
                  <span className="min-w-0 grow basis-72 font-medium">{c.sentence}</span>
                  <Status status={STATES[c.status][0]} tone={STATES[c.status][1]} />
                  <span className="shrink-0 text-[12px] text-muted sm:w-20 sm:text-right">{ago(c.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {!demo && <Policies insurers={desk.insurers} />}
      {!demo && <Corrections kinds={desk.kinds} />}
    </>
  );
}

function Send({ desk, me }: { desk: ChangeDesk; me: string }) {
  const navigate = useNavigate();
  const [subject, setSubject] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      navigate('/app/changes/' + (await createChange({ by: me, subject, text })).id);
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit} className={card + ' shadow-lift'}>
      <div className="flex flex-wrap items-center gap-3 border-b-[1.5px] border-ink px-4 py-3">
        <h3 className="serif grow text-[21px]">A client’s request</h3>
        {desk.practice && <Button size="sm" variant="outline" onClick={() => { setSubject('Fwd: New truck'); setText(SAMPLE); }}>Use the sample</Button>}
      </div>
      <label className="block border-b border-line px-4 py-3">
        <span className="block text-[12.5px] font-semibold">Subject</span>
        <input value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={200} className="mt-1 w-full bg-transparent text-[14.5px] outline-none" />
      </label>
      <label className="block px-4 py-3">
        <span className="block text-[12.5px] font-semibold">The email, as the client wrote it</span>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={8} maxLength={20000} required className="mt-1 w-full resize-y bg-transparent text-[14px] leading-relaxed outline-none" />
      </label>
      {error && <div className="px-4 pb-3"><Problem text={error} /></div>}
      <div className="flex flex-wrap items-center justify-end gap-3 rounded-b-[8px] border-t-[1.5px] border-ink bg-paper px-4 py-3">
        <span className="mr-auto text-[12.5px] text-muted">{me ? 'Nothing is submitted without your approval.' : 'Choose your name above to start.'}</span>
        <Button type="submit" disabled={busy || !me || !text.trim()}>{busy ? 'Sending in' : 'Send it in'}</Button>
      </div>
    </form>
  );
}

const COLUMNS = ['client', 'email', 'insurer', 'number', 'line'] as const;

function Policies({ insurers }: { insurers: string[] }) {
  const list = useRemote(listPolicies);
  const [error, setError] = useState('');
  async function upload(file: File | undefined, refresh: () => void) {
    if (!file) return;
    setError('');
    try {
      const rows = parseCsv(await file.text());
      const lacking = ['client', 'insurer', 'number'].filter((c) => !rows.length || !(c in rows[0]));
      if (lacking.length) return setError(`The file needs a first row with the names ${COLUMNS.join(', ')}. Missing: ${lacking.join(', ')}.`);
      if (list.state === 'ready' && list.data.length > 0 && !window.confirm(`Replace the ${list.data.length} policies on the list with the ${rows.length} in this file?`)) return;
      await setPolicies(rows.map((r) => Object.fromEntries(COLUMNS.map((c) => [c, r[c] ?? ''])) as unknown as AgencyPolicy));
      refresh();
    } catch (e) {
      setError(message(e));
    }
  }
  return (
    <section className="mt-12">
      <h3 className={heading}>Your clients’ policies</h3>
      <p className="mt-2 max-w-[66ch] text-[13px] text-ink-2">A request is matched against this list. When it could mean more than one policy, you are asked. The insurers set up here are {insurers.join(', ') || 'none yet'}.</p>
      <Remote r={list}>
        {(rows, refresh) => (
          <>
            <label className="mt-3 inline-flex cursor-pointer items-center gap-1.5 text-[13px] font-semibold text-brand underline focus-within:outline-2 focus-within:outline-brand">
              <FileUp size={14} /> {rows.length ? 'Replace the list with a CSV file' : 'Add a CSV file'}
              <input type="file" accept=".csv" className="sr-only" onChange={(e) => { void upload(e.target.files?.[0], refresh); e.target.value = ''; }} />
            </label>
            <span className="ml-3 font-mono text-[11.5px] text-muted">{COLUMNS.join(', ')}</span>
            {error && <div className="mt-2"><Problem text={error} /></div>}
            {rows.length > 0 && (
              <details className="mt-3" open={rows.length <= 6}>
                <summary className="cursor-pointer text-[13px] font-semibold">{rows.length} policies</summary>
                <div className="overflow-x-auto">
                  <table className="mt-1 w-full min-w-[34rem] text-left text-[13px]">
                    <thead><tr className="text-[12px] text-muted"><th className="py-1.5 pr-4 font-medium">Client</th><th className="pr-4 font-medium">Policy</th><th className="pr-4 font-medium">Line</th><th className="pr-4 font-medium">Insurer</th><th className="font-medium">Email</th></tr></thead>
                    <tbody>{rows.map((p) => <tr key={p.insurer + p.number} className="border-t border-line"><td className="py-1.5 pr-4 font-medium">{p.client}</td><td className="pr-4 font-mono text-[12px]">{p.number}</td><td className="pr-4">{p.line}</td><td className="pr-4">{p.insurer}</td><td>{p.email}</td></tr>)}</tbody>
                  </table>
                </div>
              </details>
            )}
          </>
        )}
      </Remote>
    </section>
  );
}

function Corrections({ kinds }: { kinds: ChangeKind[] }) {
  const list = useRemote(listCorrections);
  const [error, setError] = useState('');
  const label = (field: string) => kinds.flatMap((k) => k.fields).find((f) => f.name === field)?.label.toLowerCase() ?? field;
  const change = (run: Promise<unknown>, refresh: () => void) => run.then(() => { setError(''); refresh(); }, (e) => setError(message(e)));
  return (
    <section className="mt-12">
      <h3 className={heading}>What it has learned from you</h3>
      <Remote r={list}>
        {(rows, refresh) => rows.length === 0 ? <p className="py-3 text-[13px] text-muted">When you correct a name and choose to remember it, it is listed here. You can change or delete it at any time.</p> : (
          <ul>
            {rows.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line py-2 text-[13px]">
                <span className="grow basis-64">At {c.insurer}, for the {label(c.field)} <b className="font-semibold">“{c.said}”</b> use</span>
                <input aria-label={`What to use for ${c.said}`} defaultValue={c.used} onBlur={(e) => e.target.value.trim() && e.target.value !== c.used && void change(setCorrection(c.id, e.target.value), refresh)} className={input} />
                <span className="text-[12px] text-muted">{c.made_by}, {ago(c.made_at)}</span>
                <button type="button" aria-label={`Forget ${c.said}`} onClick={() => void change(forgetCorrection(c.id), refresh)} className="grid size-8 place-items-center text-muted hover:text-ember"><Trash2 size={14} /></button>
              </li>
            ))}
          </ul>
        )}
      </Remote>
      {error && <Problem text={error} />}
    </section>
  );
}

/* ───────────────────────── One of them ───────────────────────── */

export function ChangeOne() {
  const { id = '' } = useParams();
  const { org } = useOrg();
  if (org === 'demo') {
    const change = DEMO.changes.find((c) => c.id === id);
    return <Page wide>{change ? <One change={change} desk={DEMO.desk} /> : <Empty title="That change is not in the demonstration." action={<Button to="/app/changes">See the recorded ones</Button>} />}</Page>;
  }
  return <Live key={id} id={id} />;
}

function Live({ id }: { id: string }) {
  const desk = useRemote(listChanges);
  const change = useRemote(() => getChange(id), 1200, id);
  const [me, setMe] = useMe(desk.state === 'ready' ? desk.data.staff ?? [] : []);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  if (desk.state === 'error') return <Page><Problem text={desk.error} /></Page>;
  if (change.state === 'error') return <Page><Problem text={change.error} /></Page>;
  if (desk.state !== 'ready' || change.state !== 'ready') return <Page><Loading label="Opening the change" /></Page>;
  async function act(what: ChangeAct) {
    setBusy(true);
    setError('');
    try {
      await actOnChange(id, me, what);
    } catch (e) {
      setError(message(e));
    }
    if (change.state === 'ready') change.refresh();
    setBusy(false);
  }
  return (
    <Page wide>
      <div className="mb-2 flex justify-end"><Me staff={desk.data.staff} me={me} onChange={setMe} /></div>
      <One change={change.data} desk={desk.data} act={me && !busy ? act : undefined} live error={error} />
    </Page>
  );
}

type Acting = { change: PolicyChange; act?: (what: ChangeAct) => void };

function One({ change: c, desk, act, live = false, error = '' }: Acting & { desk: ChangeDesk; live?: boolean; error?: string }) {
  const kind = desk.kinds.find((k) => k.name === c.kind);
  const insurer = c.policy?.insurer ?? 'the insurer';
  const canEdit = ['question', 'code', 'waiting', 'stopped'].includes(c.status);
  return (
    <div className="grid gap-x-10 gap-y-8 pb-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-3 text-[13px] text-muted">
          <Link to="/app/changes" className="font-semibold text-ink underline">Policy changes</Link>
          <Status status={STATES[c.status][0]} tone={STATES[c.status][1]} />
          {!live && <DemoNote>Recorded run</DemoNote>}
        </div>
        <h2 className="display mt-3 text-[clamp(1.6rem,3.4vw,2.4rem)] leading-[1.12] text-balance">{c.sentence}</h2>
        <p className="sr-only" role="status">{STATES[c.status][0]}</p>
        <div className="mt-6 space-y-6">
          {error && <Problem text={error} />}
          {c.notice && c.status !== 'unclear' && <p className="flex gap-2.5 rounded-[8px] border-[1.5px] border-ink bg-amber-wash px-3.5 py-3 text-[13.5px]"><TriangleAlert size={17} className="mt-0.5 shrink-0 text-amber" />{c.notice}</p>}
          {BUSY.includes(c.status) && <Loading label={c.status === 'reading' ? 'Reading the email' : c.status === 'filling' ? `Filling in ${insurer}’s form. Nothing is being submitted` : `Submitting to ${insurer}`} />}
          {c.status === 'code' && <Code insurer={insurer} act={act} />}
          {c.status === 'unclear' && <Unclear change={c} insurer={insurer} act={act} />}
          {c.confirmation && <Confirmed change={c} insurer={insurer} />}
          {(c.status === 'waiting' || c.status === 'done' || c.status === 'unclear') && c.rows.length > 0 && <Form change={c} insurer={insurer} />}
          {c.status === 'waiting' && live && (
            <div className="flex flex-wrap items-center gap-3">
              <Button size="lg" disabled={!act} onClick={() => act?.({ do: 'approve', form: c.fingerprint })}><Check size={17} /> Approve and submit</Button>
              <span className="text-[12.5px] text-muted">{act ? `This sends exactly the values above to ${insurer}, once.` : 'Choose your name first.'}</span>
            </div>
          )}
          {c.reply && <LetterBox key={c.reply.body} which="reply" title="Reply to the client" letter={c.reply} mail={desk.sends_mail} act={act} live={live} />}
          {canEdit && kind !== undefined && c.status === 'waiting' && <details><summary className="cursor-pointer text-[13.5px] font-semibold">Correct something</summary><Edit key={c.fingerprint} change={c} kinds={desk.kinds} act={act} live={live} /></details>}
          {(c.status === 'question' || c.status === 'stopped') && <Edit key={c.status + c.log.length} change={c} kinds={desk.kinds} act={act} live={live} />}
          {c.question && c.status === 'question' && <LetterBox key={c.question.body} which="question" title="Ask the client" letter={c.question} mail={desk.sends_mail} act={act} live={live} />}
          {live && (canEdit || c.status === 'reading' || c.status === 'filling') && <Button variant="danger" size="sm" disabled={!act} onClick={() => window.confirm('Drop this change? Nothing will be submitted.') && act?.({ do: 'drop' })}>Drop this change</Button>}
        </div>
      </div>
      <aside className="min-w-0 space-y-8">
        <Email change={c} />
        <section>
          <h3 className={heading}>What happened</h3>
          <ol className="mt-3 border-l-2 border-ink">
            {c.log.map((l, i) => (
              <li key={i} className="relative pb-3 pl-5 text-[13px]">
                <span aria-hidden className="absolute top-1.5 -left-[6px] size-2.5 rounded-full border-2 border-ink bg-pop" />
                <span className="flex justify-between gap-3"><b className="font-semibold">{l.who}</b><time dateTime={l.at} className="shrink-0 text-[11.5px] text-muted">{new Date(l.at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}</time></span>
                <span className="block break-words text-ink-2">{l.what}</span>
              </li>
            ))}
          </ol>
        </section>
      </aside>
    </div>
  );
}

const ORIGIN: Record<ValueFrom, string> = { client: 'The client wrote', not_stated: 'Not in the email', staff: 'Entered by staff', remembered: 'Used before' };

function Form({ change: c, insurer }: { change: PolicyChange; insurer: string }) {
  const filled = c.rows.filter((r) => r.field && r.value);
  const others = c.rows.filter((r) => !(r.field && r.value));
  return (
    <section>
      <h3 className={heading}>{c.status === 'waiting' ? `What ${insurer} will get` : `What was on ${insurer}’s form`}</h3>
      <p className="mt-2 text-[12.5px] text-muted">Policy <b className="font-mono font-medium text-ink">{c.policy?.number}</b>, {c.policy?.client}. These values were read back from the insurer’s own page.</p>
      <div className={card + ' mt-3 overflow-hidden'}>
        {filled.map((r) => {
          const odd = r.wanted !== null || r.from === 'not_stated' || !!r.note;
          return (
            <div key={r.label} className={'grid gap-x-6 gap-y-1 border-b-[1.5px] border-ink px-4 py-3 last:border-0 sm:grid-cols-2 ' + (odd ? 'bg-amber-wash' : '')}>
              <div className="min-w-0">
                <span className="block text-[12px] text-muted">{r.label}</span>
                <span className="serif block text-[18px] leading-snug break-words">{r.value}</span>
              </div>
              <div className="min-w-0 text-[13px] sm:border-l sm:border-line sm:pl-6">
                <span className="block text-[12px] text-muted">{r.from ? ORIGIN[r.from] : ''}{r.from === 'staff' && r.quote ? '. The client wrote' : ''}</span>
                {r.quote && r.from !== 'not_stated' && <q className="break-words">{r.quote}</q>}
                {r.note && <span className="block text-[12.5px] font-medium">{r.note}</span>}
                {r.wanted !== null && <span className="block font-semibold text-ember">You asked for {r.wanted}. The insurer’s page shows something else.</span>}
              </div>
            </div>
          );
        })}
      </div>
      {c.left_out.length > 0 && <p className="mt-2 text-[13px] font-medium">The form has no place for: {c.left_out.join(', ').toLowerCase()}. Tell {insurer} another way.</p>}
      {c.starts_in_the_past && <p className="mt-2 text-[13px] font-medium">The start date was already past when this came in.</p>}
      {others.length > 0 && (
        <details className="mt-3 text-[13px]">
          <summary className="cursor-pointer font-semibold">{others.length} other {others.length === 1 ? 'field' : 'fields'} on the form</summary>
          <dl className="mt-1">{others.map((r) => <div key={r.label} className="flex justify-between gap-4 border-b border-line py-1.5"><dt className="text-ink-2">{r.label}</dt><dd className="font-mono text-[12px]">{r.value || 'empty'}</dd></div>)}</dl>
        </details>
      )}
    </section>
  );
}

function Edit({ change: c, kinds, act, live }: Acting & { kinds: ChangeKind[]; live: boolean }) {
  const [kind, setKind] = useState(c.kind);
  const [policy, setPolicy] = useState(c.policy ? c.policy.insurer + '\n' + c.policy.number : '');
  const [values, setValues] = useState<Record<string, string>>({});
  const [remember, setRemember] = useState<string[]>([]);
  const all = useRemote(() => (live ? listPolicies() : Promise.resolve(c.policy ? [c.policy] : c.maybe)));
  const rows = all.state === 'ready' ? all.data : [];
  const near = rows.filter((p) => c.maybe.some((m) => m.number === p.number && m.insurer === p.insurer));
  const fields = kinds.find((k) => k.name === kind)?.fields ?? [];
  const option = (p: AgencyPolicy) => <option key={p.insurer + p.number} value={p.insurer + '\n' + p.number}>{p.client}, {p.line} {p.number} ({p.insurer})</option>;
  function submit(e: React.FormEvent) {
    e.preventDefault();
    const chosen = policy.split('\n');
    act?.({ do: 'edit', kind: kind || undefined, policy: policy ? [chosen[0], chosen[1]] : undefined, values: Object.fromEntries(Object.entries(values).filter(([name]) => fields.some((f) => f.name === name))), remember: remember.filter((r) => r in values) });
  }
  return (
    <form onSubmit={submit} className={card + ' mt-3'}>
      <fieldset disabled={!live} className="grid gap-x-6 gap-y-4 p-4 sm:grid-cols-2">
        <label className="block">
          <span className="block text-[12.5px] font-semibold">What to do</span>
          <select required value={kind} onChange={(e) => setKind(e.target.value)} className={input + ' mt-1 w-full'}>
            <option value="" disabled>Choose</option>
            {kinds.map((k) => <option key={k.name} value={k.name}>{k.label}</option>)}
          </select>
        </label>
        <label className="block">
          <span className="block text-[12.5px] font-semibold">Policy{!c.policy && c.maybe.length > 1 && <span className="ml-1.5 font-normal text-amber">It could be {c.maybe.length} of them</span>}</span>
          <select required value={policy} onChange={(e) => setPolicy(e.target.value)} className={input + ' mt-1 w-full'}>
            <option value="" disabled>Choose</option>
            {near.length > 0 && <optgroup label="Named in the email">{near.map(option)}</optgroup>}
            <optgroup label="All policies">{rows.filter((p) => !near.includes(p)).map(option)}</optgroup>
          </select>
        </label>
        {fields.map((f) => {
          const known = c.kind === kind ? c.values[f.name] : undefined;
          const value = values[f.name] ?? known?.value ?? '';
          const set = (v: string) => setValues((all) => ({ ...all, [f.name]: v }));
          const options = c.kind === kind ? c.options[f.name] : undefined;
          const wanting = c.kind === kind && c.missing.includes(f.name);
          const style = (wanting && !values[f.name] ? wanted : input) + ' mt-1 w-full';
          return (
            <div key={f.name}>
              <label className="block">
                <span className="block text-[12.5px] font-semibold">{f.label}{!f.required && <span className="ml-1.5 font-normal text-muted">Optional</span>}</span>
                {options ? (
                  <select value={options.includes(value) ? value : ''} onChange={(e) => set(e.target.value)} className={style}>
                    <option value="" disabled>Choose from the insurer’s list</option>
                    {options.map((o) => <option key={o}>{o}</option>)}
                  </select>
                ) : <input type={f.is === 'date' ? 'date' : 'text'} value={value} onChange={(e) => set(e.target.value)} maxLength={300} className={style + (f.is === 'vin' ? ' font-mono' : '')} />}
              </label>
              {known?.said && known.said !== value && !known.note && <p className="mt-1 text-[12px] text-ink-2">The email says “{known.said}”.</p>}
              {known?.note && <p className="mt-1 text-[12px] text-ink-2">{known.note}</p>}
              {f.is === 'text' && known?.said && values[f.name] && values[f.name] !== known.said && (
                <label className="mt-1.5 flex items-start gap-2 text-[12.5px]">
                  <input type="checkbox" checked={remember.includes(f.name)} onChange={(e) => setRemember((r) => (e.target.checked ? [...r, f.name] : r.filter((x) => x !== f.name)))} className="mt-0.5 accent-[var(--color-brand)]" />
                  Use this for “{known.said}” from now on, with this insurer
                </label>
              )}
            </div>
          );
        })}
      </fieldset>
      {live && (
        <div className="flex flex-wrap items-center justify-end gap-3 rounded-b-[8px] border-t-[1.5px] border-ink bg-paper px-4 py-3">
          <span className="mr-auto text-[12.5px] text-muted">The form is filled in next, and then waits for your approval.</span>
          <Button type="submit" disabled={!act}>{c.status === 'stopped' && Object.keys(values).length === 0 ? 'Try again' : 'Save and go on'}</Button>
        </div>
      )}
    </form>
  );
}

function Code({ insurer, act }: { insurer: string; act?: Acting['act'] }) {
  const [code, setCode] = useState('');
  return (
    <form onSubmit={(e) => { e.preventDefault(); act?.({ do: 'code', code }); setCode(''); }} className={card + ' flex flex-wrap items-end gap-3 p-4'}>
      <label className="block grow basis-56">
        <span className="block text-[13px] font-semibold">{insurer} sent a one-time code to your phone or email. Enter it here.</span>
        <input value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" inputMode="numeric" maxLength={20} required className={input + ' mt-2 w-full font-mono text-[16px]'} />
      </label>
      <Button type="submit" disabled={!act || !code.trim()}>Continue</Button>
    </form>
  );
}

function Unclear({ change: c, insurer, act }: Acting & { insurer: string }) {
  const [number, setNumber] = useState('');
  return (
    <section className="rounded-[10px] border-2 border-ember bg-ember-wash p-4">
      <h3 className="serif text-[21px]">It may or may not have gone through</h3>
      <p className="mt-1 text-[13.5px]">{c.notice} Mycel will not submit it again. Look up policy {c.policy?.number} on {insurer}’s site and say what you find.</p>
      <form onSubmit={(e) => { e.preventDefault(); act?.({ do: 'settle', went_through: true, confirmation: number }); }} className="mt-4 flex flex-wrap items-end gap-3">
        <label className="block grow basis-48"><span className="block text-[12.5px] font-semibold">Confirmation number on the site</span><input value={number} onChange={(e) => setNumber(e.target.value)} maxLength={60} required className={input + ' mt-1 w-full'} /></label>
        <Button type="submit" disabled={!act || !number.trim()}>It went through</Button>
        <Button variant="quiet" disabled={!act} onClick={() => window.confirm(`Are you sure ${insurer} does not have this change? It will be filled in again for a new approval.`) && act?.({ do: 'settle', went_through: false })}>It is not there</Button>
      </form>
    </section>
  );
}

function Confirmed({ change: c, insurer }: { change: PolicyChange; insurer: string }) {
  const done = c.confirmation!;
  return (
    <section className="rounded-[10px] border-2 border-ink bg-pop p-4 text-pop-ink">
      <span className="block text-[12.5px] font-semibold">{insurer}’s confirmation number</span>
      <span className="display block text-[clamp(1.8rem,5vw,2.8rem)] leading-tight break-words">{done.number}</span>
      <span className="mt-1 block text-[13px]">{done.in_force ? 'Their page says the change is in force.' : 'They have not confirmed yet that the change is in force.'} {c.approval ? `Approved by ${c.approval.by}.` : ''} {done.by ? `Looked up by ${done.by}.` : ''}</span>
    </section>
  );
}

function LetterBox({ which, title, letter, mail, act, live }: { which: 'question' | 'reply'; title: string; letter: Letter; mail: boolean; act?: Acting['act']; live: boolean }) {
  const [body, setBody] = useState(letter.body);
  const [copied, setCopied] = useState(false);
  const sent = letter.sent_at !== null;
  return (
    <section className={card}>
      <div className="flex flex-wrap items-baseline gap-x-3 border-b-[1.5px] border-ink px-4 py-3">
        <h3 className="serif text-[21px]">{title}</h3>
        <span className="text-[12.5px] text-muted">{letter.to || 'No email address on file'}</span>
      </div>
      <label className="block px-4 py-3">
        <span className="block text-[12.5px] font-semibold">{letter.subject}</span>
        <textarea value={body} readOnly={sent || !live} onChange={(e) => setBody(e.target.value)} rows={Math.min(16, body.split('\n').length + 1)} className="mt-2 w-full resize-y bg-transparent text-[14px] leading-relaxed outline-none" />
      </label>
      {(sent || live) && (
        <div className="flex flex-wrap items-center justify-end gap-3 rounded-b-[8px] border-t-[1.5px] border-ink bg-paper px-4 py-3">
          {sent ? <span className="mr-auto text-[12.5px] text-ink-2">Sent by {letter.sent_by}, {ago(letter.sent_at!)}</span> : (
            <>
              <span className="mr-auto text-[12.5px] text-muted">{mail ? 'Read it before you send it.' : 'This server sends no email. Copy the letter and send it yourself.'}</span>
              <Button variant="quiet" onClick={() => navigator.clipboard.writeText(body).then(() => setCopied(true), () => setCopied(false))}>{copied ? 'Copied' : 'Copy'}</Button>
              <Button variant="quiet" disabled={!act} onClick={() => act?.({ do: 'send', letter: which, body, by_hand: true })}>I sent it</Button>
              {mail && letter.to && <Button disabled={!act} onClick={() => act?.({ do: 'send', letter: which, body, by_hand: false })}><Mail size={15} /> Send</Button>}
            </>
          )}
        </div>
      )}
    </section>
  );
}

/** The email, with the words the values came from marked. */
function Email({ change: c }: { change: PolicyChange }) {
  const marks = Object.values(c.values)
    .filter((v) => v.quote)
    .map((v) => [c.body.indexOf(v.quote), v.quote.length])
    .filter(([at]) => at >= 0)
    .sort(([a], [b]) => a - b)
    .reduce<[number, number][]>((all, [at, n]) => {
      const last = all[all.length - 1];
      if (last && at <= last[1]) last[1] = Math.max(last[1], at + n);
      else all.push([at, at + n]);
      return all;
    }, []);
  let from = 0;
  const parts: React.ReactNode[] = [];
  for (const [a, b] of marks) {
    parts.push(c.body.slice(from, a), <mark key={a} className="bg-pop px-0.5 text-pop-ink">{c.body.slice(a, b)}</mark>);
    from = b;
  }
  parts.push(c.body.slice(from));
  return (
    <section>
      <h3 className={heading}>The client’s request</h3>
      <p className="mt-2 text-[12.5px] text-muted">Sent in by {c.from}, {ago(c.created_at)}</p>
      <div className={card + ' mt-2 p-4 text-[13.5px] leading-relaxed'}>
        {c.subject && <p className="mb-2 font-semibold">{c.subject}</p>}
        <p className="break-words whitespace-pre-wrap">{parts}</p>
      </div>
    </section>
  );
}
