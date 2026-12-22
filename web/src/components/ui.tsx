import { Moon, Sun } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTheme } from '../lib/hooks';

export function Mark({ size = 22, className = '' }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden className={className}>
      <g fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
        <path d="M16 26V16" />
        <path d="M16 16C16 10.500 10.500 11 7.500 6.500" />
        <path d="M16 16c0-4.500 5-5.500 8.500-10" />
        <path d="M16 20c3.500 0 5.500-1.200 8-3" />
      </g>
      <g fill="currentColor">
        <circle cx="16" cy="26" r="2.600" />
        <circle cx="7.500" cy="6.500" r="2.200" />
        <circle cx="24.500" cy="6" r="2.200" />
        <circle cx="24" cy="17" r="1.900" />
      </g>
    </svg>
  );
}

export function Wordmark({ to = '/', className = '' }: { to?: string; className?: string }) {
  return (
    <Link to={to} aria-label="Mycel home" className={'inline-flex items-center gap-2 text-ink ' + className}>
      <Mark className="text-brand" />
      <span className="font-display text-[25px] leading-none font-bold tracking-[-0.02em]">mycel</span>
    </Link>
  );
}

const variants = {
  solid: 'press bg-brand text-brand-ink',
  outline: 'press bg-pop text-pop-ink',
  quiet: 'press bg-surface text-ink',
  ghost: 'text-ink-2 hover:text-ink hover:bg-sunk border border-transparent',
  danger: 'press bg-ember-wash text-ember',
} as const;

type ButtonProps = {
  variant?: keyof typeof variants;
  size?: 'sm' | 'md' | 'lg';
  to?: string;
  href?: string;
  className?: string;
  children: React.ReactNode;
} & Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'className'>;

export function Button({ variant = 'solid', size = 'md', to, href, className = '', children, ...rest }: ButtonProps) {
  const cls =
    'inline-flex shrink-0 items-center justify-center gap-2 rounded-[6px] font-semibold whitespace-nowrap disabled:pointer-events-none disabled:opacity-45 ' +
    { sm: 'h-7 px-2.5 text-[12.5px]', md: 'h-9 px-4 text-[13.5px]', lg: 'h-12 px-6 text-[15px]' }[size] +
    ' ' +
    variants[variant] +
    ' ' +
    className;
  if (to) return <Link to={to} className={cls}>{children}</Link>;
  if (href) return <a href={href} className={cls}>{children}</a>;
  return <button type="button" {...rest} className={cls}>{children}</button>;
}

export function ThemeToggle({ className = '' }: { className?: string }) {
  const [theme, toggle] = useTheme();
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
      className={'grid size-8 place-items-center rounded-[3px] text-muted hover:bg-sunk hover:text-ink ' + className}
    >
      {theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}
    </button>
  );
}

/** Marks anything that is not coming from the running Mycel server. */
export function DemoNote({ children = 'Demonstration data', className = '' }: { children?: React.ReactNode; className?: string }) {
  return (
    <span className={'inline-flex items-center gap-1.5 border border-dashed border-line-2 px-1.5 py-0.5 font-mono text-[10.5px] text-muted ' + className}>
      <span aria-hidden className="size-1.5 rounded-full border border-muted" />
      {children}
    </span>
  );
}

const tones = {
  active: 'bg-brand',
  done: 'bg-lilac',
  waiting: 'bg-amber',
  failed: 'bg-ember',
  idle: 'bg-line-2',
} as const;
export type Tone = keyof typeof tones;

export function toneOf(status: string): Tone {
  const s = status.toLowerCase();
  if (/(run|active|progress|connected|healthy|live)/.test(s)) return 'active';
  if (/(complet|done|deliver|verified|accepted|approved)/.test(s)) return 'done';
  if (/(await|pending|wait|schedul|candidate|paused|degraded)/.test(s)) return 'waiting';
  if (/(fail|error|reject|rolled|denied|revoked)/.test(s)) return 'failed';
  return 'idle';
}

export function Status({ status, tone, className = '' }: { status: string; tone?: Tone; className?: string }) {
  const t = tone ?? toneOf(status);
  return (
    <span className={'inline-flex items-center gap-1.5 text-[12px] whitespace-nowrap text-ink-2 ' + className}>
      <span className="relative grid size-2 place-items-center">
        {t === 'active' && <span className={'pulse-ring absolute inset-0 rounded-full ' + tones[t]} />}
        <span className={'size-1.5 rounded-full ' + tones[t]} />
      </span>
      {status}
    </span>
  );
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-3 py-10 text-[13px] text-muted">
      <Mark size={16} className="animate-pulse text-brand" />
      {label}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div role="alert" className="border border-ember/40 bg-ember-wash px-4 py-3 text-[13px]">
      <p className="font-medium text-ember">The Mycel server did not answer.</p>
      <p className="mt-1 text-ink-2">
        Start it with <code className="font-mono text-[12px]">cargo run -p mycel-server</code> and try again.
        <span className="mt-1 block font-mono text-[11px] break-all text-muted">{error.slice(0, 200)}</span>
      </p>
      {retry && (
        <Button variant="danger" size="sm" className="mt-3" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="border border-dashed border-line-2 px-6 py-10 text-center">
      <Mark size={22} className="mx-auto text-lilac" />
      <p className="serif mt-3 text-[19px]">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-[46ch] text-[13px] text-muted">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="border border-line-2 px-1 font-mono text-[10.5px] text-muted">{children}</kbd>;
}
