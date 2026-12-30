/** Outside AIs: a key for each, the services it opens, and the calls it made. */
import { Copy, Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Status, type Tone } from '../components/ui';
import { createKey, listCalls, listIntegrations, listKeys, revokeKey, type AccessKey, type OutsideCall } from '../lib/api';
import { useRemote } from '../lib/hooks';
import { ago } from './data';
import { Remote } from './Pages';
import { input } from './SolveFields';

const heading = 'serif border-b-[1.5px] border-ink pb-1.5 text-[18px]';
const card = 'rounded-[10px] border-2 border-ink bg-surface';
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));
const STATES: Record<OutsideCall['status'], [string, Tone]> = {
  waiting: ['Waiting for you', 'waiting'], approved: ['Running', 'active'], running: ['Running', 'active'], done: ['Done', 'done'],
  failed: ['Failed', 'failed'], unknown: ['Check whether it was done', 'failed'], rejected: ['Did not run', 'idle'],
};

function Copied({ name, text }: { name: string; text: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="mt-3">
      <p className="text-[12.5px] font-semibold">{name}</p>
      <div className="mt-1 flex items-start gap-2">
        <code className="min-w-0 grow rounded-[6px] border-[1.5px] border-ink bg-paper px-2.5 py-2 font-mono text-[12px] break-all text-ink">{text}</code>
        <Button size="sm" variant="outline" aria-label={`Copy: ${name}`} onClick={() => navigator.clipboard.writeText(text).then(() => setDone(true), () => setDone(false))}><Copy size={13} /> {done ? 'Copied' : 'Copy'}</Button>
      </div>
    </div>
  );
}

function Make({ onDone }: { onDone: () => void }) {
  const services = useRemote(listIntegrations);
  const [name, setName] = useState('');
  const [picked, setPicked] = useState<string[]>([]);
  const [made, setMade] = useState<{ name: string; key: string } | null>(null);
  const [error, setError] = useState('');
  if (made)
    return (
      <div className="rounded-[10px] border-2 border-ink bg-pop p-4 text-pop-ink sm:p-5" role="status">
        <p className="serif text-[20px]">Copy this key now.</p>
        <p className="text-[13px]">Mycel keeps only a hash of it, so it is not shown again.</p>
        <Copied name={`The key for ${made.name}`} text={made.key} />
        <Copied name="To add it to Claude Code" text={`claude mcp add --transport http mycel ${location.origin}/mcp --header "Authorization: Bearer ${made.key}"`} />
        <Button className="mt-4" onClick={onDone}>I have copied it</Button>
      </div>
    );
  return (
    <Remote r={services}>
      {(all) => all.length === 0 ? <p className="text-[13.5px]">No service is connected yet. <Link to="/app/connections" className="font-semibold underline">Connect one</Link> first.</p> : (
        <form
          className={card + ' p-4 sm:p-5'}
          onSubmit={(e) => {
            e.preventDefault();
            setError('');
            createKey({ name, services: picked }).then(setMade, (why) => setError(message(why)));
          }}
        >
          <label className="block text-[13px]">Name of the AI or the device<input value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '-'))} required maxLength={40} placeholder="claude-code-laptop" className={input + ' mt-1 block w-full max-w-sm font-mono text-[13px]'} /></label>
          <fieldset className="mt-4"><legend className="text-[13px]">Services it may use</legend>
            <div className="mt-1.5 flex flex-wrap gap-2">
              {all.map((s) => (
                <label key={s.name} className={'flex cursor-pointer items-center gap-2 rounded-[6px] border-[1.5px] border-ink px-3 py-1.5 text-[13px] has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-brand ' + (picked.includes(s.name) ? 'bg-pop font-semibold text-pop-ink' : 'bg-paper')}>
                  <input type="checkbox" className="accent-ink" checked={picked.includes(s.name)} onChange={(e) => setPicked(e.target.checked ? [...picked, s.name] : picked.filter((p) => p !== s.name))} />{s.name}
                </label>
              ))}
            </div>
          </fieldset>
          {error && <p role="alert" className="mt-3 border-[1.5px] border-ember bg-ember-wash px-3 py-2 text-[13px] text-ember">{error}</p>}
          <div className="mt-4 flex gap-2"><Button type="submit" disabled={!name || picked.length === 0}>Make the key</Button><Button variant="quiet" onClick={onDone}>Cancel</Button></div>
        </form>
      )}
    </Remote>
  );
}

function Made({ call }: { call: OutsideCall }) {
  const [short, args] = call.command.replace(/^use /, '').split(/ \| (.*)/s);
  const [name, tone] = STATES[call.status];
  return (
    <li className="border-b border-line last:border-0">
      <details className="group px-4 py-2.5">
        <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1"><span className="min-w-0 grow basis-60"><b className="font-semibold">{short}</b> <span className="text-[12.5px] text-muted">by {call.key}, {ago(call.created_at)}</span></span><Status status={name} tone={tone} /></summary>
        <pre className="mt-2 overflow-x-auto rounded-[6px] border border-line bg-paper p-2.5 font-mono text-[12px] whitespace-pre-wrap break-words">{args}{call.output ? `\n\n${call.output}` : ''}</pre>
      </details>
    </li>
  );
}

export function OutsideAis() {
  const keys = useRemote(listKeys, 5000);
  const calls = useRemote(listCalls, 4000);
  const [making, setMaking] = useState(false);
  const [error, setError] = useState('');
  const end = (k: AccessKey) => {
    if (!window.confirm(`Revoke the key of ${k.name}? It stops working at once, and its waiting calls will not run.`)) return;
    setError('');
    revokeKey(k.id).then(() => keys.state === 'ready' && keys.refresh(), (e) => setError(message(e)));
  };
  return (
    <section className="mt-10">
      <h2 className={heading}>Other AIs</h2>
      <p className="mt-2 max-w-[70ch] text-[14px] text-ink-2">Claude Code or any other AI that speaks MCP can use your connected services with a key of its own. Its calls follow the same <Link to="/app/rules" className="font-semibold underline">rules</Link> and wait in the same inbox as those of your agents.</p>
      <div className="mt-4 max-w-3xl">{making ? <Make onDone={() => { setMaking(false); if (keys.state === 'ready') keys.refresh(); }} /> : <Button onClick={() => setMaking(true)}><Plus size={15} /> Make a key</Button>}</div>
      {error && <p role="alert" className="mt-3 text-[13px] text-ember">{error}</p>}
      <Remote r={keys}>
        {(all) => all.length === 0 ? null : (
          <ul className={card + ' mt-5'}>
            {all.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b-[1.5px] border-ink px-4 py-3 last:border-0">
                <span className={'min-w-0 grow basis-60 ' + (k.revoked_at ? 'opacity-55' : '')}><b className="font-semibold">{k.name}</b><span className="block text-[12.5px] text-muted">{k.services ? k.services.join(', ') : 'Every connected service'}. {k.revoked_at ? `Revoked ${ago(k.revoked_at)}` : k.last_used_at ? `Last used ${ago(k.last_used_at)}` : 'Not used yet'}.</span></span>
                {!k.revoked_at && <Button size="sm" variant="danger" onClick={() => end(k)}>Revoke</Button>}
              </li>
            ))}
          </ul>
        )}
      </Remote>
      <Remote r={calls}>
        {(all) => all.length === 0 ? null : <><h3 className="mt-7 text-[13px] font-semibold">Their latest calls</h3><ul className={card + ' mt-2'}>{all.map((c) => <Made key={c.id} call={c} />)}</ul></>}
      </Remote>
    </section>
  );
}
