/** Asks for the access token of a server that was started with MYCEL_TOKEN. */
import { useState } from 'react';
import { Button, Mark } from '../components/ui';
import { input } from './SolveFields';

export function Gate({ onOpen, onDemo }: { onOpen: () => void; onDemo: () => void }) {
  const [token, setToken] = useState('');
  const [wrong, setWrong] = useState('');
  const [busy, setBusy] = useState(false);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await fetch('/api/session', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }) });
      if (res.ok) return onOpen();
      setWrong(await res.text());
    } catch {
      setWrong('The server did not answer. Try again.');
    }
    setBusy(false);
  };
  return (
    <main className="grid min-h-dvh place-items-center bg-paper p-4">
      <form onSubmit={send} className="w-full max-w-[420px] rounded-[10px] border-2 border-ink bg-surface p-6 shadow-[6px_6px_0_var(--color-ink)]">
        <Mark size={28} className="text-brand" />
        <h1 className="serif mt-3 text-[28px]">Sign in</h1>
        <label className="mt-4 block text-[13px] font-semibold" htmlFor="token">Access token</label>
        <p id="token-help" className="mt-1 text-[12.5px] text-muted">The MYCEL_TOKEN this server was started with. This browser stays signed in for a month.</p>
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
