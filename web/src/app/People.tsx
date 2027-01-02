/** The people who share this server, the role of each, and links to let them in. */
import { Copy, Plus } from 'lucide-react';
import { useState } from 'react';
import { Button, DemoNote, Status } from '../components/ui';
import { addPerson, changePerson, listPeople, type Person, type Role } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago, useMe, useOrg } from './data';
import { Page, Remote } from './Pages';
import { input } from './SolveFields';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const ROLES: [Role, string, string][] = [
  ['reader', 'Reader', 'Sees everything and changes nothing.'],
  ['member', 'Member', 'Runs checks and agents, and works on problems.'],
  ['manager', 'Manager', 'Also approves plans and calls, and says when a problem is gone.'],
  ['admin', 'Admin', 'Also sets rules, connections, keys and people.'],
];
const person = (id: string, name: string, role: Role, seen: number | null): Person => {
  const at = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();
  return { id, name, role, created_at: at(40), joined_at: seen === null ? null : at(39), seen_at: seen === null ? null : at(seen), removed_at: null };
};
const DEMO = [person('1', 'Ines Okafor', 'admin', 0), person('2', 'Jonas Weber', 'manager', 1), person('3', 'Mei Tanaka', 'member', 0), person('4', 'Outside auditor', 'reader', null)];

const Roles = ({ value, onChange, label }: { value: Role; onChange: (r: Role) => void; label: string }) => (
  <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as Role)} className={input}>{ROLES.map(([role, name]) => <option key={role} value={role}>{name}</option>)}</select>
);

function LinkOf({ name, code, onDone }: { name: string; code: string; onDone: () => void }) {
  const [said, setSaid] = useState('Copy');
  const link = `${location.origin}/app#join=${code}`;
  return (
    <div className="max-w-3xl rounded-[10px] border-2 border-ink bg-pop p-4 text-pop-ink sm:p-5" role="status">
      <p className="serif text-[20px]">Send this link to {name}.</p>
      <p className="text-[13px]">It works once, within 7 days, and is not shown again. Whoever opens it first gets in as {name}.</p>
      <div className="mt-3 flex flex-wrap items-start gap-2">
        <code className="min-w-0 grow basis-60 rounded-[6px] border-[1.5px] border-ink bg-paper px-2.5 py-2 font-mono text-[12px] break-all text-ink">{link}</code>
        <Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(link).then(() => setSaid('Copied'), () => setSaid('Select it and copy'))}><Copy size={13} /> {said}</Button>
      </div>
      <Button className="mt-4" onClick={onDone}>Done</Button>
    </div>
  );
}

export function People() {
  const demo = useOrg().org === 'demo';
  const me = useMe();
  const people = useRemote(() => (demo ? Promise.resolve(DEMO) : listPeople()), demo ? 0 : 10000, demo ? 'demo' : 'local');
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [role, setRole] = useState<Role>('member');
  const [link, setLink] = useState<{ name: string; code: string } | null>(null);
  const [error, setError] = useState('');
  const run = async (work: () => Promise<{ name: string; code: string | null }>) => {
    setError('');
    try {
      const { name, code } = await work();
      if (code) setLink({ name, code });
      setAdding(false);
      setName('');
      if (people.state === 'ready') people.refresh();
    } catch (e) {
      setError(message(e));
    }
  };
  const change = (p: Person, to: Parameters<typeof changePerson>[1]) => run(async () => ({ name: p.name, code: await changePerson(p.id, to) }));
  if (!demo && !me.required)
    return <Page><p className="max-w-[64ch] text-[14.5px]">This server was started without an access token, so only this computer can reach it and there is nobody to let in. Set MYCEL_TOKEN and start it again to invite people.</p></Page>;
  return (
    <Page>
      <p className="max-w-[64ch] text-[14.5px]">Everyone here signs in under their own name, and the history of each problem shows who did what. You are the owner if you signed in with the access token.</p>
      <dl className="mt-5 grid max-w-3xl gap-x-6 gap-y-2 text-[13.5px] sm:grid-cols-2">{ROLES.map(([r, n, about]) => <div key={r} className="border-t border-line pt-2"><dt className="font-semibold">{n}</dt><dd className="text-muted">{about}</dd></div>)}</dl>
      {demo ? <DemoNote className="mt-5">Invented people. Changes here are not saved</DemoNote> : (
        <section className="mt-7">
          {link ? <LinkOf key={link.code} {...link} onDone={() => setLink(null)} /> : adding ? (
            <form className="flex max-w-3xl flex-wrap items-end gap-3 rounded-[10px] border-2 border-ink bg-surface p-4" onSubmit={(e) => { e.preventDefault(); void run(async () => { const made = await addPerson({ name, role }); return { name: made.person.name, code: made.code }; }); }}>
              <label className="grow basis-52 text-[13px]">Name<input autoFocus required minLength={2} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className={input + ' mt-1 block w-full'} /></label>
              <label className="text-[13px]">Role<span className="mt-1 block"><Roles label="Role" value={role} onChange={setRole} /></span></label>
              <Button type="submit" disabled={name.trim().length < 2}>Make the link</Button><Button variant="quiet" onClick={() => setAdding(false)}>Cancel</Button>
            </form>
          ) : <Button onClick={() => setAdding(true)}><Plus size={15} /> Invite somebody</Button>}
        </section>
      )}
      {error && <p role="alert" className="mt-4 max-w-3xl border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
      <section className="mt-9 pb-10">
        <h2 className={heading}>People</h2>
        <Remote r={people}>
          {(all) => all.length === 0 ? <p className="mt-4 text-[14px] text-muted">Nobody has been invited yet.</p> : (
            <ul>{all.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line py-3">
                <span className={'min-w-0 grow basis-52 ' + (p.removed_at ? 'opacity-60' : '')}><b className="font-semibold">{p.name}</b>{p.name === me.name && !demo && ' (you)'}<span className="block text-[12.5px] text-muted">{p.removed_at ? `Removed ${ago(p.removed_at)}` : p.seen_at ? `Last here ${ago(p.seen_at)}` : `Invited ${ago(p.created_at)}`}</span></span>
                {p.removed_at ? <Status status="No access" tone="idle" /> : demo ? <span className="text-[13px]">{ROLES.find(([r]) => r === p.role)![1]}</span> : <>
                  {!p.joined_at && <Status status="Has not joined" tone="waiting" />}
                  <Roles label={`Role of ${p.name}`} value={p.role} onChange={(r) => void change(p, { role: r })} />
                  <Button size="sm" variant="outline" aria-label={`New link for ${p.name}`} onClick={() => void change(p, 'invite')}>New link</Button>
                  <Button size="sm" variant="danger" aria-label={`Remove ${p.name}`} onClick={() => { if (window.confirm(`Remove ${p.name}? They are signed out at once, and nobody can use this name again.`)) void change(p, 'remove'); }}>Remove</Button>
                </>}
              </li>
            ))}</ul>
          )}
        </Remote>
      </section>
    </Page>
  );
}
