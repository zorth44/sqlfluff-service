import { useEffect, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { Pause, Play } from 'lucide-react';
import { useLivePause } from '@/api/queries';
import { useIdleFlag } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { BrandMark } from './BrandMark';
import { ThemeToggle } from './ThemeToggle';

export interface WallLayoutProps {
  title?: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
}

/**
 * Wall mode: no rail, three telemetry columns, large type, Esc exits.
 * Chrome fades after 12 s of inactivity and returns on pointer/key activity.
 */
export function WallLayout({ title = zh.pages.wall.title, subtitle, children }: WallLayoutProps) {
  const navigate = useNavigate();
  const idle = useIdleFlag(12_000);
  const { paused, togglePaused } = useLivePause();

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') navigate('/');
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [navigate]);

  return (
    <div className="wall" data-idle={idle}>
      <header className="wall-chrome flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <BrandMark size={22} className="text-accent" />
          <div>
            <div className="wall-label">{zh.wall.eyebrow}</div>
            <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h1 className="text-[20px] font-semibold tracking-[-0.02em] text-ink">{title}</h1>
              {subtitle && <span className="text-[12px] text-muted">{subtitle}</span>}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={togglePaused}
            aria-pressed={!paused}
            title={paused ? zh.ribbon.resumeLive : zh.ribbon.pauseLive}
            className={cn(
              'inline-flex h-7 items-center gap-1.5 rounded-[4px] border px-2 text-[10px] font-medium tracking-[0.08em]',
              paused
                ? 'border-line-strong bg-panel2 text-faint'
                : 'border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft text-ok-ink',
            )}
          >
            {paused ? <Play size={11} strokeWidth={2} /> : <Pause size={11} strokeWidth={2} />}
            {paused ? zh.wall.paused : zh.wall.live}
          </button>
          <ThemeToggle />
          <span className="kbd ml-1">Esc</span>
        </div>
      </header>

      <main className="wall-grid">{children}</main>

      <footer className="wall-chrome mono flex items-center justify-between text-[10px] tracking-[0.12em] text-faint">
        <span>{zh.wall.hint}</span>
        <span>{zh.app.singleInstance}</span>
      </footer>
    </div>
  );
}
