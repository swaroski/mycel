/** Signs in to a server that was started with MYCEL_TOKEN, with that token or with a link. */
import { useState } from 'react';
import { Button, Mark } from '../components/ui';
import { openSession, type Session } from '../lib/api';
import { input } from './SolveFields';

const box = 'w-full max-w-[420px] rounded-[10px] border-2 border-ink bg-surface p-6 shadow-[6px_6px_0_var(--color-ink)]';

/** Trades a link for a sign-in. It waits for a click, because a link works once. */
export function Join({ code, me, onOpen, onClose }: { code: string; me: Session; onOpen: () => Promise<void>; onClose: () => void }) {
  const [wrong, setWrong] = useState('');
  const [busy, setBusy] = useState(false);
  const join = async () => {
    setBusy(true);
    setWrong('');
    try {
      await openSession({ invitation: code });
      return await onOpen();
    } catch (e) {
      setWrong(e instanceof Error ? e.message : String(e));
    }
    setBusy(false);
  };
  return (
    <main className="grid min-h-dvh place-items-center bg-paper p-4">
      <div className={box}>
        <Mark size={28} className="text-brand" />
        <h1 className="serif mt-3 text-[28px]">You are invited</h1>
        <p className="mt-2 text-[14px] text-ink-2">Joining signs this browser in to the company's workspace. It stays signed in until you have been away for a month.</p>
        {me.signed_in && <p className="mt-3 border-[1.5px] border-ink bg-lilac-wash px-3 py-2 text-[13px]">You are signed in here as {me.name ?? 'the owner'}. Joining replaces that in this browser.</p>}
        {wrong && <p role="alert" className="mt-3 text-[13px] text-ember">{wrong}</p>}
        <div className="mt-5 flex items-center justify-between gap-3">
          <Button onClick={join} disabled={busy}>{busy ? 'Joining' : 'Join'}</Button>
          <button type="button" onClick={onClose} className="text-[13px] text-brand underline">Not now</button>
        </div>
      </div>
    </main>
  );
}

export function Gate({ onOpen, onDemo }: { onOpen: () => void; onDemo: () => void }) {
  const [token, setToken] = useState('');
  const [wrong, setWrong] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await openSession({ token });
      return onOpen();
    } catch (e) {
      setWrong(e instanceof TypeError ? 'The server did not answer. Try again.' : e instanceof Error ? e.message : String(e));
    }
    setBusy(false);
  };
  return (
    <main className="grid min-h-dvh place-items-center bg-paper p-4">
      <form onSubmit={send} className={box}>
        <Mark size={28} className="text-brand" />
        <h1 className="serif mt-3 text-[28px]">Sign in</h1>
        <label className="mt-4 block text-[13px] font-semibold" htmlFor="token">Access token</label>
        <p id="token-help" className="mt-1 text-[12.5px] text-muted">The MYCEL_TOKEN this server was started with. This browser stays signed in for a month. If you were invited, open your link instead.</p>
        <input id="token" type="password" autoComplete="current-password" required autoFocus value={token} onChange={(e) => setToken(e.target.value)} aria-describedby="token-help" className={input + ' mt-2 w-full'} />
        {wrong && <p role="alert" className="mt-2 text-[13px] text-ember">{wrong}</p>}
        <div className="mt-5 flex items-center justify-between gap-3">
          <Button type="submit" disabled={busy || !token.trim()}>{busy ? 'Signing in' : 'Sign in'}</Button>
          <button type="button" onClick={onDemo} className="text-[13px] text-brand underline">See the demonstration</button>
        </div>
      </form>
    </main>
  );
}
