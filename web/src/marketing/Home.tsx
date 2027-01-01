import { ArrowRight, Check, Dot, Pause, Play, RotateCcw, RotateCw, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button } from '../components/ui';
import { useReducedMotion, useScrollProgress } from '../lib/hooks';
import { Boundaries, Connect, Learn, Packs, Recover, Solves, WorkWithoutLimits } from './HomeSections';
import { SolversBand } from './Solvers';
import Scene, { SCENARIOS, STAGES, logFor } from './Scene';

const RUN_SECONDS = 17;
const HOLD_SECONDS = 4;

function LogIcon({ kind }: { kind: string }) {
  const I = kind === 'fail' ? X : kind === 'heal' ? RotateCw : kind === 'done' || kind === 'learn' ? Check : Dot;
  return <I size={12} aria-hidden className="mt-[2px] shrink-0 opacity-70" />;
}

function HeroDemo() {
  const reduced = useReducedMotion();
  const [t, setT] = useState(reduced ? 6.99 : 0);
  const [playing, setPlaying] = useState(!reduced);
  const [which, setWhich] = useState(0);
  const sc = SCENARIOS[which];
  const logRef = useRef<HTMLOListElement>(null);

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    let last = performance.now();
    let hold = 0;
    const tick = (now: number) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      setT((prev) => {
        if (prev >= 6.99) {
          hold += dt;
          if (hold > HOLD_SECONDS) {
            hold = 0;
            setWhich((w) => (w + 1) % SCENARIOS.length);
            return 0;
          }
          return prev;
        }
        return Math.min(6.99, prev + (dt * 7) / RUN_SECONDS);
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing]);

  const lines = logFor(sc).filter(([at]) => t >= at);
  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [lines.length]);

  const stage = Math.min(6, Math.floor(t));
  return (
    <div id="demo" className="scroll-mt-20">
      <div className="flex flex-col gap-x-4 gap-y-2 sm:flex-row sm:items-end">
        <span className="serif shrink-0 text-[17px] sm:pb-2">Watch it take on</span>
        <div role="tablist" aria-label="Example objective" className="flex min-w-0 items-end gap-1 overflow-x-auto">
        {SCENARIOS.map((s, i) => (
          <button
            key={s.field}
            type="button"
            role="tab"
            aria-selected={i === which}
            onClick={() => {
              setWhich(i);
              setT(reduced ? 6.99 : 0);
              setPlaying(!reduced);
            }}
            className={'shrink-0 rounded-t-[8px] border-2 border-b-0 border-ink px-3.5 py-2 text-[14px] font-semibold transition-colors ' + (i === which ? 'bg-brand text-brand-ink' : 'bg-surface text-ink hover:bg-pop hover:text-pop-ink')}
          >
            {s.pick}
          </button>
        ))}
        </div>
      </div>
      <div className="overflow-hidden rounded-[10px] rounded-tl-none border-2 border-ink bg-surface shadow-lift">
      <div className="flex items-center gap-3 bg-brand px-3 py-2 text-brand-ink sm:px-4">
        <span className="font-mono text-[11px]">Demonstration</span>
        <div role="tablist" aria-label="Demonstration stage" className="ml-auto hidden items-center gap-px sm:flex">
          {STAGES.map((s, i) => (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={i === stage}
              onClick={() => {
                setPlaying(false);
                setT(i === 0 ? 0.69 : i + 0.9);
              }}
              className={'px-2 py-1 text-[11.5px] transition-colors ' + (i === stage ? 'rounded-[4px] bg-pop font-semibold text-pop-ink' : 'opacity-75 hover:opacity-100')}
            >
              {s}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => {
            if (t >= 6.99) setT(0);
            setPlaying((p) => !p || t >= 6.99);
          }}
          aria-label={playing ? 'Pause demonstration' : t >= 6.99 ? 'Replay demonstration' : 'Play demonstration'}
          className="ml-auto grid size-7 place-items-center rounded-[4px] border border-brand-ink/60 hover:bg-pop hover:text-pop-ink sm:ml-2"
        >
          {playing ? <Pause size={13} /> : t >= 6.99 ? <RotateCcw size={13} /> : <Play size={13} />}
        </button>
      </div>
      <div className="grid lg:grid-cols-[1fr_19rem]">
        <div className="relative aspect-[4/5] [--scene:var(--surface)] sm:aspect-[16/10] lg:aspect-auto lg:min-h-[34rem]">
          <Scene t={t} sc={sc} motion={playing} />
        </div>
        <div className="flex flex-col border-t border-line lg:border-t-0 lg:border-l">
          <div className="flex items-baseline justify-between border-b border-line px-4 py-2.5">
            <span className="text-[12.5px] font-medium">Run log</span>
            <span className="num font-mono text-[11px] text-muted">
              {String(Math.floor((t / 7) * 11)).padStart(2, '0')}:{String(Math.floor((((t / 7) * 11) % 1) * 60)).padStart(2, '0')} min
            </span>
          </div>
          <ol ref={logRef} aria-live="off" className="h-36 space-y-2 overflow-y-auto px-4 py-3 font-mono text-[11.5px] leading-snug lg:h-0 lg:grow">
            {lines.map(([at, kind, text]) => (
              <li key={at} className={'fade-in flex gap-2 ' + (kind === 'fail' ? 'text-ember' : kind === 'done' || kind === 'learn' ? 'text-brand' : 'text-ink-2')}>
                <LogIcon kind={kind} />
                {text}
              </li>
            ))}
          </ol>
          <div className="border-t border-line px-4 py-2.5">
            <div className="flex justify-between font-mono text-[10.5px] text-muted">
              <span>budget</span>
              <span className="num">${(sc.cost * Math.min(1, t / 6.1)).toFixed(2)} / ${sc.budget.toFixed(2)}</span>
            </div>
            <div className="mt-1.5 h-[3px] bg-line">
              <div className="h-full bg-brand" style={{ width: `${Math.min(1, t / 6.1) * (sc.cost / sc.budget) * 100}%` }} />
            </div>
          </div>
        </div>
      </div>
      </div>
    </div>
  );
}

function Hero() {
  return (
    <section className="mx-auto max-w-[1360px] px-5 pt-14 pb-20 sm:px-8 sm:pt-20">
      <div className="grid items-end gap-x-10 gap-y-8 lg:grid-cols-12">
        <h1 className="display rise text-[clamp(3rem,8.6vw,6rem)] lg:col-span-8">
          Intelligence that <em>works together.</em>
        </h1>
        <div className="rise lg:col-span-4 lg:pb-3" style={{ animationDelay: '0.12s' }}>
          <p className="max-w-[40ch] text-[16.5px] leading-relaxed text-ink-2">
            Mycel assembles intelligent agents around your objectives. They collaborate, adapt, recover from failures
            and learn with every task.
          </p>
          <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-3">
            <Button to="/app" size="lg" className="h-14 px-7 text-[17px]">
              Start working <ArrowRight size={18} />
            </Button>
            <a href="#demo" className="text-[15.5px] font-semibold underline decoration-2 underline-offset-4 hover:text-brand">
              See Mycel in action
            </a>
          </div>
          <p className="mt-4 text-[13.5px] text-muted">Free and open source. Opens the workspace in your browser.</p>
        </div>
      </div>
      <div className="rise mt-12 sm:mt-16" style={{ animationDelay: '0.24s' }}>
        <HeroDemo />
      </div>
    </section>
  );
}

const CHAPTER: [string, string][] = [
  ['You say what you want done.', 'Write the objective the way you would brief a colleague. You set a budget and how much say you want along the way.'],
  ['It finds what it can use.', 'Mycel looks across your connected tools and data for anything relevant. Finding a tool does not grant access to it. Each use is checked against your permissions.'],
  ['Specialists form around the work.', 'Nobody draws an org chart first. Agents appear with the roles this objective needs and claim their own tasks.'],
  ['They compare notes.', 'Findings pass between agents as they arrive. When the work needs a skill nobody has, the swarm asks for another specialist. Here it asks for a verifier.'],
  ['Something breaks. The work continues.', 'A data source goes down mid-run. The agent finds another authorized source for the same data and carries on. The broken tool gets its own repair proposal.'],
  ['The fix is remembered.', 'A recovery that worked and passed validation becomes a skill. The next run that meets the same failure starts with the answer.'],
  ['You get the result, with its evidence.', 'The network hands back one deliverable. Every claim in it links to the evidence an independent agent reproduced.'],
];

/** The scroll chapter: the same scene, driven by scroll, pinned while its story is told. */
function ManyMinds() {
  const [ref, p] = useScrollProgress<HTMLElement>();
  const reduced = useReducedMotion();
  const t = Math.min(6.99, p * 7.35);
  const stage = Math.floor(t);

  if (reduced) {
    return (
      <section data-theme="brand" className="border-y-2 border-[#111014] bg-paper px-5 py-24 sm:px-8">
        <div className="mx-auto max-w-[1360px]">
          <h2 className="display text-[clamp(2.4rem,6vw,4.5rem)]">One objective. <em>Many minds.</em></h2>
          <ol className="mt-12 grid gap-x-10 gap-y-8 md:grid-cols-2">
            {CHAPTER.map(([title, body], i) => (
              <li key={title} className="border-t border-line pt-4">
                <span className="font-mono text-[11px] text-muted">{STAGES[i]}</span>
                <h3 className="serif mt-1 text-[24px] leading-tight">{title}</h3>
                <p className="mt-2 max-w-[52ch] text-ink-2">{body}</p>
              </li>
            ))}
          </ol>
          <div className="relative mt-14 aspect-[4/5] border border-line sm:aspect-[16/9]">
            <Scene t={6.99} sc={SCENARIOS[1]} motion={false} />
          </div>
        </div>
      </section>
    );
  }

  return (
    <section ref={ref} data-theme="brand" className="relative h-[720vh] border-y-2 border-[#111014] bg-paper">
      <div className="sticky top-0 flex h-dvh flex-col overflow-hidden lg:flex-row">
        <div className="flex shrink-0 flex-col px-5 pt-20 sm:px-8 lg:w-[38%] lg:justify-between lg:pt-24 lg:pb-12 lg:pl-[max(2rem,calc((100vw-1360px)/2+2rem))]">
          <h2 className="display text-[clamp(2rem,4.6vw,4rem)]">
            One objective. <em>Many minds.</em>
          </h2>
          <div className="relative mt-5 h-[9.5rem] lg:mt-0 lg:h-[15rem]">
            {CHAPTER.map(([title, body], i) => (
              <div
                key={title}
                aria-hidden={i !== stage}
                className="absolute inset-0 transition-[opacity,transform,filter] duration-500 ease-out-expo"
                style={{
                  opacity: i === stage ? 1 : 0,
                  transform: `translateY(${i === stage ? 0 : i < stage ? -16 : 16}px)`,
                  filter: i === stage ? 'none' : 'blur(4px)',
                }}
              >
                <h3 className="serif text-[21px] leading-tight sm:text-[28px]">{title}</h3>
                <p className="mt-2 max-w-[44ch] text-[13.5px] text-ink-2 sm:text-[15px]">{body}</p>
              </div>
            ))}
          </div>
          <ol className="hidden gap-px lg:flex" aria-label="Stages">
            {STAGES.map((s, i) => (
              <li key={s} className="flex-1">
                <div className="h-[5px] bg-line">
                  <div className="h-full bg-pop" style={{ width: `${Math.min(1, Math.max(0, t - i)) * 100}%` }} />
                </div>
                <span className={'mt-2 block text-[11px] transition-colors ' + (i === stage ? 'text-ink' : 'text-muted')}>{s}</span>
              </li>
            ))}
          </ol>
        </div>
        <div className="relative min-h-0 grow border-t border-line lg:border-t-0 lg:border-l">
          <Scene t={t} sc={SCENARIOS[1]} />
        </div>
      </div>
    </section>
  );
}

function FinalCta() {
  const [objective, setObjective] = useState('');
  const navigate = useNavigate();
  return (
    <section data-theme="light" className="border-t-2 border-ink bg-pop text-pop-ink" style={{ '--mark': '#ffffff' } as React.CSSProperties}>
      <div className="mx-auto max-w-[1360px] px-5 py-24 sm:px-8 sm:py-32">
        <h2 className="display max-w-[14ch] text-[clamp(2.8rem,8vw,6rem)]">
          What will you put Mycel <em>to work on?</em>
        </h2>
        <form
          className="mt-12 flex flex-col gap-4 rounded-[10px] border-2 border-ink bg-surface p-4 shadow-lift sm:flex-row sm:items-end sm:p-6"
          onSubmit={(e) => {
            e.preventDefault();
            navigate('/app' + (objective.trim() ? `?objective=${encodeURIComponent(objective.trim())}` : ''));
          }}
        >
          <label className="grow">
            <span className="text-[13px] text-muted">Your objective</span>
            <textarea
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              rows={2}
              maxLength={2000}
              placeholder="Compare our three largest suppliers and show where we can save."
              className="serif mt-1 block w-full resize-none bg-transparent text-[clamp(1.25rem,2.4vw,1.9rem)] leading-snug outline-none placeholder:text-line-2"
            />
          </label>
          <Button type="submit" size="lg" className="h-14 px-7">
            Start working <ArrowRight size={16} />
          </Button>
        </form>
        <p className="mt-4 text-[14px]">Opens the workspace with your objective filled in. Nothing runs until you press Start.</p>
      </div>
    </section>
  );
}

export default function Home() {
  return (
    <>
      <Hero />
      <SolversBand />
      <Solves />
      <ManyMinds />
      <WorkWithoutLimits />
      <Packs />
      <Connect />
      <Recover />
      <Learn />
      <Boundaries />
      <FinalCta />
    </>
  );
}
