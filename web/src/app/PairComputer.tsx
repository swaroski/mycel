/** Pairs the computer that an old program runs on, with a one-time code. */
import { useEffect, useState } from 'react';
import { Button } from '../components/ui';
import { connectorCode, type Connector } from '../lib/api';
import { input } from './SolveFields';

const panel = 'rounded-[10px] border-[1.5px] border-ink bg-surface';

export function PairComputer({ computers }: { computers: Connector[] }) {
  const [name, setName] = useState('');
  const [made, setMade] = useState<{ name: string; code: string; at: number } | null>(null);
  const [error, setError] = useState('');
  const paired = made && computers.find((c) => c.service === made.name && c.paired_at && Date.parse(c.paired_at) >= made.at);
  const online = !!paired && paired.online;
  useEffect(() => {
    if (!online) return;
    const t = setTimeout(() => setMade(null), 6000);
    return () => clearTimeout(t);
  }, [online]);
  return (
    <section className={panel + ' mt-3 p-3'}>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setError('');
          // A minute of slack, since this clock and the server's may differ.
          connectorCode(name).then((code) => setMade({ name, code, at: Date.now() - 60_000 }), (why) => setError(why instanceof Error ? why.message : String(why)));
        }}
      >
        <span className="font-semibold">Connect an old program on a computer</span>
        <label className="grow basis-44"><span className="sr-only">Name for the program</span><input value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-'))} required maxLength={40} placeholder="office-books" className={input + ' w-full font-mono text-[12.5px]'} /></label>
        <Button type="submit" variant="outline" disabled={!name}>Make a pairing code</Button>
      </form>
      {error && <p role="alert" className="mt-2 text-[12.5px] text-ember">{error}</p>}
      {made && (
        <div role="status" className="mt-3 rounded-[8px] border-[1.5px] border-ink bg-pop p-3 text-pop-ink">
          {paired ? <p className="font-semibold">{online ? `${made.name} is connected.` : 'Paired. Now start it on that computer with: mycel-connector run'}</p> : (
            <>
              <p className="serif text-[24px] tracking-wide">{made.code}</p>
              <p className="mt-1 text-[12.5px]">It works once, for ten minutes. On the computer that runs the program, type:</p>
              <pre className="mt-2 overflow-x-auto rounded-[6px] border-[1.5px] border-ink bg-paper p-2 font-mono text-[12px] text-ink">{`mycel-connector pair ${location.origin} ${made.code}\nmycel-connector run`}</pre>
            </>
          )}
        </div>
      )}
      <p className="mt-2 text-[12px] text-muted">The connector on that computer calls out to this server, so no port has to be opened. So far it comes with a made-up company to try it on.</p>
    </section>
  );
}
