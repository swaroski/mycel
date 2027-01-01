import { ArrowRight, ChevronDown } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { title } from '../app/solve';
import { Button } from '../components/ui';
import { H2 } from './HomeSections';
// The files come from each solver's own description. python/tests/test_site.py says when they differ.
import SOLVERS from './solvers.json';

type Solver = (typeof SOLVERS)[number];
const AREAS = [...new Set(SOLVERS.map((s) => s.area))];

const STEPS: [string, string][] = [
  ['Give it your files', 'Save your tables as CSV. You do not have to connect an account or a system.'],
  ['An algorithm works it out', 'It is an ordinary program with no AI model in it, and it shows how it reached the answer.'],
  ['Separate code checks it', 'The checker reads your files again. If the answer fails, Mycel tells you which check it failed.'],
];

function Steps() {
  return (
    <ol className="grid gap-x-10 gap-y-7 md:grid-cols-3">
      {STEPS.map(([name, what], i) => (
        <li key={name} className="border-t-2 border-ink pt-4">
          <h3 className="serif text-[21px] leading-tight"><span className="num mr-2.5 inline-grid size-7 place-items-center rounded-full border-2 border-[#111014] bg-pop font-sans text-[13px] font-semibold text-pop-ink">{i + 1}</span>{name}</h3>
          <p className="mt-2 max-w-[44ch] text-[14.5px] text-ink-2">{what}</p>
        </li>
      ))}
    </ol>
  );
}

/* ───────────────────────── On the home page ───────────────────────── */

const SHOWN = ['document-audit', 'failure-predictor', 'distribution-planner', 'workforce-scheduler', 'waste-reduction', 'llm-optimizer'];

export function SolversBand() {
  return (
    <section data-theme="dark" className="border-y-2 border-[#111014] bg-paper">
      <div className="mx-auto max-w-[1360px] px-5 py-24 sm:px-8 sm:py-32">
        <div className="grid gap-x-10 gap-y-8 lg:grid-cols-12">
          <H2 className="lg:col-span-7">Checked answers <em>from your own files.</em></H2>
          <p className="max-w-[46ch] self-end text-[16px] text-ink-2 lg:col-span-5">
            Mycel comes with {SOLVERS.length} solvers. Each is an ordinary program that answers one question from your
            own tables. You can use them on their own, or let your agents use them.
          </p>
        </div>
        <div aria-hidden className="mt-14 hidden grid-cols-[1fr_1fr_17rem] gap-x-10 pb-3 text-[12.5px] text-muted md:grid">
          <span>Question</span><span>You give it</span><span className="text-right">What it found in the example</span>
        </div>
        <ul className="mt-14 border-t-2 border-ink md:mt-0">
          {SHOWN.map((name) => SOLVERS.find((s) => s.name === name)!).map((s) => (
            <li key={s.name}>
              <Link to={'/solvers#' + s.name} className="group grid items-baseline gap-x-10 gap-y-1.5 border-b border-line-2 py-5 transition-[background-color,padding] duration-300 ease-out-expo hover:bg-pop hover:px-5 hover:text-pop-ink md:grid-cols-[1fr_1fr_17rem]">
                <span className="serif text-[22px] leading-tight sm:text-[25px]">{s.question}</span>
                <span className="text-[14.5px] text-ink-2 group-hover:text-pop-ink">{s.give}</span>
                <span className="font-display text-[22px] leading-tight font-bold text-pop group-hover:text-pop-ink md:text-right">{s.worth}</span>
              </Link>
            </li>
          ))}
        </ul>
        <p className="mt-4 text-[13px] text-muted">The results are for the example files that come with each solver, and amounts have no currency. Yours will differ.</p>
        <div className="mt-14"><Steps /></div>
        <Button to="/solvers" variant="outline" size="lg" className="mt-12">See all {SOLVERS.length} solvers <ArrowRight size={16} /></Button>
      </div>
    </section>
  );
}

/* ───────────────────────── The page with all of them ───────────────────────── */

const label = 'mb-1 block text-[12px] text-muted';

function Row({ s, open, onToggle }: { s: Solver; open: boolean; onToggle: () => void }) {
  return (
    <li id={s.name} className={'scroll-mt-20 border-b border-line-2 py-6 ' + (open ? 'bg-surface px-4 sm:px-5' : '')}>
      <div className="grid gap-x-8 gap-y-4 md:grid-cols-2 xl:grid-cols-[1.25fr_1fr_1fr_1.25fr]">
        <div>
          <h3 className="serif text-[21px] leading-snug">{s.question}</h3>
          <button type="button" aria-expanded={open} aria-controls={s.name + '-files'} onClick={onToggle} className="mt-2 inline-flex items-center gap-1.5 text-[13px] font-semibold text-brand underline underline-offset-4">
            {title(s.name)}: files and columns <ChevronDown size={14} className={'transition-transform ' + (open ? 'rotate-180' : '')} />
          </button>
        </div>
        <p className="text-[14.5px]"><span className={label}>You give it</span>{s.give}</p>
        <p className="text-[14.5px]"><span className={label}>You get</span>{s.get}</p>
        <div>
          <span className={label}>What it was worth in the example</span>
          <p className="font-display text-[23px] leading-tight font-bold text-brand">{s.worth}</p>
          <p className="mt-1.5 text-[13.5px] text-ink-2">{s.why}</p>
        </div>
      </div>
      <div id={s.name + '-files'} hidden={!open} className="mt-6 border-t-2 border-ink pt-4">
        {!s.files.some((f) => f.needed) && <p className="mb-4 text-[13.5px]">It can start from different sets of these files. The app tells you if one is missing.</p>}
        <ul className="grid gap-x-10 gap-y-5 md:grid-cols-2">
          {s.files.map((f) => (
            <li key={f.name} className="text-[13.5px]">
              <b className="font-semibold">{title(f.name)}</b>{f.needed && <span className="ml-2 rounded-[4px] border border-ink bg-pop px-1.5 text-[11.5px] font-medium text-pop-ink">Needed</span>}
              <p className="mt-1 text-ink-2">{f.about.replaceAll('`', '')}</p>
              {f.columns.length > 0 && <p className="mt-1 font-mono text-[11.5px] break-words">{f.columns.join(', ')}</p>}
            </li>
          ))}
        </ul>
        <Button to={'/app/solve?solver=' + s.name} className="mt-6">Open it in the app <ArrowRight size={15} /></Button>
      </div>
    </li>
  );
}

export function SolversPage() {
  const { hash } = useLocation();
  const [q, setQ] = useState('');
  const [area, setArea] = useState('All');
  const [open, setOpen] = useState(hash.slice(1));
  useEffect(() => { document.title = 'Solvers · Mycel'; }, []);
  // The layout scrolls a new page to its top, and this has to come after it.
  useEffect(() => {
    const wanted = hash.slice(1);
    if (!wanted) return;
    setOpen(wanted);
    const frame = requestAnimationFrame(() => document.getElementById(wanted)?.scrollIntoView({ block: 'start', behavior: 'instant' }));
    return () => cancelAnimationFrame(frame);
  }, [hash]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = SOLVERS.filter((s) => (area === 'All' || s.area === area) && words.every((w) => [s.name, s.question, s.give, s.get, s.area].join(' ').toLowerCase().includes(w)));
  return (
    <>
      <header className="mx-auto max-w-[1360px] px-5 pt-16 pb-12 sm:px-8 sm:pt-24">
        <h1 className="display max-w-[18ch] text-[clamp(2.6rem,7vw,5rem)]">{SOLVERS.length} questions, <em>answered and checked.</em></h1>
        <p className="mt-6 max-w-[58ch] text-[17px] leading-relaxed text-ink-2">
          A solver is a program that answers one question from your own files. It is not an AI agent, and it needs no AI
          model. The solvers are free and run on your own computer.
        </p>
        <div className="mt-12"><Steps /></div>
      </header>
      <div className="mx-auto max-w-[1360px] px-5 pb-24 sm:px-8">
        <label className="block"><span className="sr-only">Search solvers</span><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search, for example invoices, staff or stock" className="h-12 w-full rounded-[8px] border-2 border-ink bg-surface px-4 text-[15px] outline-none placeholder:text-muted focus-visible:outline-2 focus-visible:outline-brand" /></label>
        <div role="group" aria-label="Area" className="mt-3 flex flex-wrap gap-1.5">
          {['All', ...AREAS].map((a) => <button key={a} type="button" aria-pressed={a === area} onClick={() => setArea(a)} className={'rounded-[6px] border-[1.5px] border-ink px-2.5 py-1 text-[13px] font-medium ' + (a === area ? 'bg-brand text-brand-ink' : 'bg-surface hover:bg-pop hover:text-pop-ink')}>{a}</button>)}
        </div>
        <p role="status" className="mt-4 text-[13.5px] text-muted">
          {list.length === SOLVERS.length ? 'Results are for the example files that come with each solver, most of them invented, unless it says otherwise. Amounts have no currency. Yours will differ.' : `${list.length} of ${SOLVERS.length} solvers`}
        </p>
        {list.length === 0 && <p className="mt-10 text-ink-2">No solver matches. In the app you can describe your question in your own words, or write a solver for it.</p>}
        {AREAS.filter((a) => list.some((s) => s.area === a)).map((a) => (
          <section key={a} className="mt-14">
            <h2 className="display border-b-2 border-ink pb-3 text-[clamp(1.9rem,4vw,2.9rem)]">{a}</h2>
            <ul>{list.filter((s) => s.area === a).map((s) => <Row key={s.name} s={s} open={open === s.name} onToggle={() => setOpen(open === s.name ? '' : s.name)} />)}</ul>
          </section>
        ))}
      </div>
    </>
  );
}
