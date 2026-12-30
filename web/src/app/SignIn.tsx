/** Signing in to a connected service with OAuth 2. */
import { useState } from 'react';
import { Button, Status, type Tone } from '../components/ui';
import { listSignIns, setUpSignIn, signOut, startSignIn, type SignIn as Saved } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago } from './data';
import { Remote } from './Pages';
import { input } from './SolveFields';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STATES: Record<Saved['state'], [string, Tone]> = { signed_in: ['Signed in', 'active'], signed_out: ['Not signed in', 'idle'], again: ['Sign in again', 'failed'] };
const FIELDS = [
  ['authorize_url', 'Authorization address', true, 'url'],
  ['token_url', 'Token address', true, 'url'],
  ['revoke_url', 'Revocation address, if it has one', false, 'url'],
  ['client_id', 'Client ID', true, 'text'],
  ['scopes', 'Scopes, with spaces between them', false, 'text'],
] as const;

function SetUp({ service, saved, returns, onDone }: { service: string; saved?: Saved; returns: string | null; onDone: () => void }) {
  const [error, setError] = useState('');
  return (
    <form
      className="mt-2 space-y-2.5"
      onSubmit={(e) => {
        e.preventDefault();
        setError('');
        const given = new FormData(e.currentTarget);
        const text = (name: string) => String(given.get(name) ?? '').trim();
        setUpSignIn(service, { authorize_url: text('authorize_url'), token_url: text('token_url'), revoke_url: text('revoke_url') || null, client_id: text('client_id'), scopes: text('scopes') }).then(onDone, (why) => setError(message(why)));
      }}
    >
      <p className="text-[12.5px] text-ink-2">The service lists these on its developer page. Register this return address there:</p>
      <code className="block rounded-[6px] border border-line bg-paper px-2 py-1.5 font-mono text-[11.5px] break-all">{returns ?? 'Set MYCEL_PUBLIC_URL first'}</code>
      {FIELDS.map(([name, label, required, type]) => <label key={name} className="block text-[12.5px]">{label}<input name={name} type={type} required={required} defaultValue={saved?.[name] ?? ''} maxLength={2000} className={input + ' mt-1 block w-full font-mono text-[12px]'} /></label>)}
      <p className="text-[12px] text-muted">If it gave you a client secret, set MYCEL_INTEGRATION_{service.toUpperCase().replaceAll('-', '_')}_CLIENT_SECRET on the server.</p>
      {error && <p role="alert" className="text-[12.5px] text-ember">{error}</p>}
      <div className="flex gap-2"><Button type="submit" size="sm">Save</Button><Button variant="quiet" size="sm" onClick={onDone}>Cancel</Button></div>
    </form>
  );
}

export function SignIn({ service }: { service: string }) {
  const all = useRemote(listSignIns, 5000);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState('');
  const refresh = () => all.state === 'ready' && all.refresh();
  return (
    <Remote r={all}>
      {({ sign_ins, return_address, missing }) => {
        const saved = sign_ins.find((s) => s.service === service);
        if (editing) return <SetUp service={service} saved={saved} returns={return_address} onDone={() => { setEditing(false); refresh(); }} />;
        const [name, tone] = saved ? STATES[saved.state] : (['', 'idle'] as const);
        return (
          <div>
            {saved && <p className="flex flex-wrap items-center gap-2"><Status status={name} tone={tone} /><span className="text-[12.5px] text-muted">{ago(saved.changed_at)}</span></p>}
            {saved?.state === 'again' && <p className="mt-1 text-[12.5px] text-ember">{service} did not renew its token, so nothing is sent to it until you sign in.</p>}
            {missing && <p className="mt-1 text-[12.5px] text-muted">{missing}</p>}
            <div className="mt-2 flex flex-wrap gap-2">
              {saved && saved.state !== 'signed_in' && <Button size="sm" disabled={!!missing} onClick={() => startSignIn(service).then((url) => location.assign(url), (e) => setNote(message(e)))}>{saved.state === 'again' ? 'Sign in again' : 'Sign in'}</Button>}
              {saved?.state === 'signed_in' && <Button variant="danger" size="sm" onClick={() => window.confirm(`Sign out of ${service}? Its tokens are deleted, and calls stop at once.`) && signOut(service).then((revoked) => { setNote(revoked === false ? `The tokens are deleted here, and ${service} did not confirm that it ended them. End the access on its own site too.` : 'Signed out.'); refresh(); }, (e) => setNote(message(e)))}>Sign out</Button>}
              <Button variant="quiet" size="sm" onClick={() => setEditing(true)}>{saved ? 'Change the setup' : 'Set up a sign-in'}</Button>
            </div>
            {note && <p role="status" className="mt-2 text-[12.5px]">{note}</p>}
          </div>
        );
      }}
    </Remote>
  );
}

/** What came of a sign-in, read once from the address the service sent the person back to. */
export function SignInResult() {
  const [found] = useState(() => new URLSearchParams(location.search));
  const [done, failed] = [found.get('signed_in'), found.get('sign_in_failed')];
  if (!done && !failed) return null;
  return <p role={failed ? 'alert' : 'status'} className={'mb-4 rounded-[8px] border-[1.5px] px-3 py-2 ' + (failed ? 'border-ember bg-ember-wash text-ember' : 'border-ink bg-pop text-pop-ink')}>{failed ? failed.slice(0, 300) : `You are signed in to ${done!.slice(0, 64)}.`}</p>;
}
