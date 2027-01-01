import { Menu, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { Button, ThemeToggle, Wordmark } from '../components/ui';

export const REPO = 'https://github.com/swaroski/mycel';

const NAV = [
  ['Product', '/product'],
  ['Solvers', '/solvers'],
  ['Solutions', '/solutions'],
  ['Developers', '/developers'],
  ['Pricing', '/pricing'],
  ['Resources', '/docs'],
] as const;

const FOOTER: [string, [string, string][]][] = [
  ['Product', [['Overview', '/product'], ['Solvers', '/solvers'], ['Integrations', '/integrations'], ['Pricing', '/pricing'], ['Changelog', '/changelog']]],
  ['Solutions', [['Software engineering', '/solutions/software-engineering'], ['Research', '/solutions/research'], ['Business operations', '/solutions/business-operations'], ['Marketing', '/solutions/marketing'], ['Financial research', '/solutions/financial-research']]],
  ['Developers', [['Developer guide', '/developers'], ['Documentation', '/docs'], ['Open-source repository', REPO]]],
  ['Company', [['About', '/about'], ['Blog', '/blog'], ['Enterprise', '/enterprise'], ['Security', '/security'], ['Contact', REPO + '/issues']]],
];

function Header() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => {
    setOpen(false);
  }, [pathname]);
  return (
    <header className="sticky top-0 z-40 border-b-2 border-ink bg-paper">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:bg-brand focus:px-3 focus:py-2 focus:text-brand-ink">
        Skip to content
      </a>
      <div className="mx-auto flex h-16 max-w-[1360px] items-center gap-8 px-5 sm:px-8">
        <Wordmark />
        <nav aria-label="Main" className="hidden items-center gap-6 md:flex">
          {NAV.map(([label, to]) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                'text-[14.5px] font-medium ' + (isActive ? 'bg-pop px-1.5 py-0.5 text-pop-ink' : 'text-ink')
              }
            >
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1.5">
          <ThemeToggle />
          <Link to="/signin" className="hidden px-3 text-[14.5px] font-medium whitespace-nowrap text-ink sm:block">
            Sign in
          </Link>
          <Button to="/app" size="md" className="hidden sm:inline-flex">
            Get started
          </Button>
          <button
            type="button"
            className="grid size-9 place-items-center md:hidden"
            aria-expanded={open}
            aria-controls="mobile-nav"
            aria-label={open ? 'Close menu' : 'Open menu'}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label="Mobile" className="fade-in border-t border-line px-5 pt-2 pb-6 md:hidden">
          {[...NAV, ['Sign in', '/signin'] as const].map(([label, to]) => (
            <Link key={to} to={to} className="serif block border-b border-line py-3 text-[22px]">
              {label}
            </Link>
          ))}
          <Button to="/app" size="lg" className="mt-5 w-full">
            Get started
          </Button>
        </nav>
      )}
    </header>
  );
}

function Footer() {
  return (
    <footer className="border-t-2 border-ink">
      <div className="mx-auto grid max-w-[1360px] gap-12 px-5 py-16 sm:px-8 lg:grid-cols-[1.3fr_3fr]">
        <div>
          <Wordmark />
          <p className="mt-4 max-w-[30ch] text-[13.5px] text-muted">
            An open-source workspace where agents organize themselves around your objectives.
          </p>
        </div>
        <div className="grid grid-cols-2 gap-x-6 gap-y-10 sm:grid-cols-4">
          {FOOTER.map(([title, links]) => (
            <nav key={title} aria-label={title}>
              <h2 className="text-[12.5px] font-medium text-ink">{title}</h2>
              <ul className="mt-3 space-y-2">
                {links.map(([label, to]) => (
                  <li key={label}>
                    {to.startsWith('/') ? (
                      <Link to={to} className="text-[13.5px] text-muted hover:text-ink">{label}</Link>
                    ) : (
                      <a href={to} className="text-[13.5px] text-muted hover:text-ink">{label}</a>
                    )}
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>
      </div>
      <div className="border-t border-line">
        <div className="mx-auto flex max-w-[1360px] flex-wrap justify-between gap-2 px-5 py-5 font-mono text-[11px] text-muted sm:px-8">
          <span>Apache-2.0 licensed. Built in Rust.</span>
          <span>© 2026 Mycel contributors</span>
        </div>
      </div>
    </footer>
  );
}

export default function MarketingLayout() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return (
    <div className="min-h-screen overflow-x-clip">
      <Header />
      <main id="main">
        <Outlet />
      </main>
      <Footer />
    </div>
  );
}
