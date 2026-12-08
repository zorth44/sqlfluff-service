import { useCallback, useEffect, useState } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import { Rail } from './Rail';
import { StatusRibbon } from './StatusRibbon';
import { DegradedBanner } from './DegradedBanner';
import { CommandPalette } from '@/components/overlays/CommandPalette';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { useMediaQuery } from '@/lib/hooks';

/**
 * 232px grouped rail + 44px sticky ribbon + content outlet.
 * The command palette is globally toggled by Cmd/Ctrl-K.
 */
export function AppShell() {
  const location = useLocation();
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const isDesktop = useMediaQuery('(min-width: 1024px)');
  const navHidden = !isDesktop && !navOpen;
  const contentInert = !isDesktop && navOpen;

  const closeNav = useCallback(() => {
    setNavOpen(false);
    window.setTimeout(() => {
      document.querySelector<HTMLElement>('[data-ops-nav-toggle]')?.focus();
    }, 0);
  }, []);

  useEffect(() => {
    if (isDesktop || !navOpen) return;
    const timer = window.setTimeout(() => {
      document.querySelector<HTMLElement>('[data-nav-initial-focus]')?.focus();
    }, 0);
    return () => window.clearTimeout(timer);
  }, [isDesktop, navOpen]);

  useEffect(() => {
    setNavOpen(false);
    setPaletteOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((previous) => !previous);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    if (!navOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeNav();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [navOpen, closeNav]);

  return (
    <div className="min-h-screen bg-bg">
      <a
        href="#ops-main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[200] focus:rounded-[4px] focus:border focus:border-line-strong focus:bg-panel focus:px-3 focus:py-2 focus:text-[12px] focus:text-ink"
      >
        {zh.a11y.skipToContent}
      </a>

      <div
        aria-hidden="true"
        onClick={closeNav}
        className={cn(
          'fixed inset-0 z-40 bg-[var(--scrim)] transition-opacity duration-[140ms] lg:hidden',
          navOpen ? 'opacity-100' : 'pointer-events-none opacity-0',
        )}
      />

      <aside
        inert={navHidden}
        role={!isDesktop && navOpen ? 'dialog' : undefined}
        aria-modal={!isDesktop && navOpen ? true : undefined}
        aria-label={!isDesktop && navOpen ? zh.a11y.mainNavigation : undefined}
        aria-hidden={navHidden ? true : undefined}
        className={cn(
          'fixed inset-y-0 left-0 z-50 w-[232px] border-r border-line bg-panel transition-transform duration-[140ms] ease-[var(--ease)] lg:translate-x-0',
          navOpen ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <Rail onNavigate={closeNav} onClose={closeNav} />
      </aside>

      <div
        inert={contentInert}
        aria-hidden={contentInert ? true : undefined}
        className="flex min-h-screen flex-col lg:pl-[232px]"
      >
        <StatusRibbon
          onOpenPalette={() => setPaletteOpen(true)}
          onOpenNav={() => setNavOpen(true)}
        />
        <DegradedBanner />
        <main id="ops-main" className="min-w-0 flex-1">
          <Outlet />
        </main>
      </div>

      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}
