/** The limits and settings a solver takes, as fields. The form and the flow builder share them. */
import type { SolverInfo } from '../lib/api';
import { title } from './solve';

export const input = 'h-9 rounded-[6px] border-[1.5px] border-ink bg-surface px-2.5 text-[13px] outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-brand';
/** The comparison a constraint takes, read from its description. */
export const sign = (about: string) => about.match(/`(>=|<=|==)`/)?.[1] ?? '>=';

export const asConstraints = (solver: SolverInfo, limits: Record<string, string>) => Object.entries(limits).filter(([name, v]) => v.trim() && name in solver.constraints).map(([name, v]) => `${name} ${sign(solver.constraints[name])} ${v.trim()}`);
export const asLimits = (constraints: string[]) => Object.fromEntries(constraints.map((c) => { const [, name, value] = c.match(/^\s*(\w+)\s*[<>=]=\s*(.+?)\s*$/) ?? []; return [name, value]; }));
export const asParameters = (params: Record<string, unknown>) => Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined && !(Array.isArray(v) && v.length === 0)));

export function Limits({ solver, values, onChange }: { solver: SolverInfo; values: Record<string, string>; onChange: (v: Record<string, string>) => void }) {
  return (
    <ul className="mt-1">
      {Object.entries(solver.constraints).map(([name, about]) => (
        <li key={name} className="border-b border-line py-2 last:border-0">
          <label className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="min-w-0 grow basis-60"><b className="font-semibold">{title(name)}</b> <span className="text-[12.5px] text-muted">{about.replace(/,? ?`[<>=]=`/, '')}</span></span>
            <span className="flex items-center gap-2"><span className="font-mono text-[12px] text-muted">{{ '>=': 'at least', '<=': 'at most', '==': 'exactly' }[sign(about)]}</span>
              <input value={values[name] ?? ''} onChange={(e) => onChange({ ...values, [name]: e.target.value })} pattern="\s*-?\d+(\.\d+)?\s*%?\s*" title="A number, or a percentage such as 95%" className={input + ' num w-28'} /></span>
          </label>
        </li>
      ))}
    </ul>
  );
}

const listed = (v: unknown) => (Array.isArray(v) ? v.join(', ') : String(v ?? ''));

export function Settings({ solver, values, onChange }: { solver: SolverInfo; values: Record<string, unknown>; onChange: (v: Record<string, unknown>) => void }) {
  return (
    <>
      {Object.entries(solver.parameters).map(([name, spec]) => {
        const kind = spec.anyOf?.find((k) => k.type !== 'null') ?? spec;
        const set = (v: unknown) => onChange({ ...values, [name]: v });
        const field = input + ' mt-1 block w-full';
        return (
          <li key={name} className="py-1.5">
            <label className="block">
              <span className="text-[12.5px]"><b className="font-semibold">{title(name)}.</b> <span className="text-muted">{spec.description}{kind.type === 'array' && '. Put commas between them'}</span></span>
              {spec.enum ? <select value={String(values[name] ?? spec.default ?? '')} onChange={(e) => set(e.target.value)} className={field}>{spec.enum.map((o) => <option key={o}>{o}</option>)}</select>
                : kind.type === 'integer' || kind.type === 'number' ? <input type="number" step={kind.type === 'integer' ? 1 : 'any'} value={String(values[name] ?? '')} placeholder={String(spec.default ?? '')} onChange={(e) => set(e.target.value === '' ? '' : +e.target.value)} className={field + ' num'} />
                  : kind.type === 'array' ? <input key={listed(values[name])} defaultValue={listed(values[name])} placeholder={listed(spec.default)} onBlur={(e) => set(e.target.value.split(',').map((x) => x.trim()).filter(Boolean))} className={field} />
                    : <input type={kind.format === 'date' ? 'date' : 'text'} value={String(values[name] ?? '')} onChange={(e) => set(e.target.value)} className={field} />}
            </label>
          </li>
        );
      })}
    </>
  );
}
