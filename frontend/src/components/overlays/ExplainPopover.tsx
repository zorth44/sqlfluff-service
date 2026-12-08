import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { CircleHelp, X } from 'lucide-react';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';

export interface ExplainPopoverProps {
  definition: ReactNode;
  source?: ReactNode;
  window?: ReactNode;
  freshness?: ReactNode;
  asOf?: string | null;
  note?: ReactNode;
  className?: string;
  label?: string;
}

const PANEL_WIDTH = 288;
const MARGIN = 8;

/**
 * Anchored definition popover for KPIs. Portal-rendered so it escapes table
 * and card overflow; flips above the trigger when there is no room below.
 */
export function ExplainPopover({
  definition,
  source,
  window: windowContent,
  freshness,
  asOf,
  note,
  className,
  label = zh.overlay.explain.trigger,
}: ExplainPopoverProps) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{ top: number; left: number }>({ top: 0, left: 0 });
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  const reposition = useCallback(() => {
    const trigger = triggerRef.current;
    const panel = panelRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const height = panel?.offsetHeight ?? 180;
    const left = Math.min(
      Math.max(MARGIN, rect.left + rect.width / 2 - PANEL_WIDTH / 2),
      Math.max(MARGIN, window.innerWidth - PANEL_WIDTH - MARGIN),
    );
    let top = rect.bottom + 6;
    if (top + height > window.innerHeight - MARGIN) {
      top = Math.max(MARGIN, rect.top - height - 6);
    }
    setPosition({ top, left });
  }, []);

  useLayoutEffect(() => {
    if (open) reposition();
  }, [open, reposition]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (!target) return;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    const onReflow = () => reposition();
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('resize', onReflow);
    document.addEventListener('scroll', onReflow, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
      window.removeEventListener('resize', onReflow);
      document.removeEventListener('scroll', onReflow, true);
    };
  }, [open, reposition]);

  const freshnessNode =
    freshness ??
    (asOf ? formatDateTime(asOf, { includeZone: true }) : undefined);

  return (
    <span className={cn('inline-flex align-middle', className)}>
      <button
        ref={triggerRef}
        type="button"
        aria-label={label}
        title={label}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((previous) => !previous)}
        className={cn(
          'inline-flex size-4 items-center justify-center rounded-full text-faint transition-colors duration-[140ms] hover:text-muted focus-visible:text-muted',
          open && 'text-accent-ink',
        )}
      >
        <CircleHelp size={11} strokeWidth={1.8} />
      </button>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            ref={panelRef}
            role="dialog"
            aria-label={zh.overlay.explain.trigger}
            style={{ top: position.top, left: position.left, width: PANEL_WIDTH }}
            className="overlay-panel fixed z-[120] animate-[ops-rise_var(--dur)_var(--ease)] p-3"
          >
            <div className="mb-2 flex items-center justify-between">
              <span className="eyebrow">{zh.overlay.explain.definition}</span>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label={zh.common.close}
                className="inline-flex size-4 items-center justify-center rounded-[2px] text-faint hover:bg-panel2 hover:text-ink"
              >
                <X size={10} strokeWidth={2} />
              </button>
            </div>
            <div className="text-[11px] leading-relaxed text-muted">{definition}</div>

            <dl className="mt-2.5 space-y-1.5 border-t border-line pt-2">
              {source && <PopoverRow label={zh.overlay.explain.source} value={source} />}
              {windowContent && (
                <PopoverRow label={zh.overlay.explain.window} value={windowContent} />
              )}
              {freshnessNode && (
                <PopoverRow label={zh.overlay.explain.freshness} value={freshnessNode} />
              )}
            </dl>

            {note && (
              <p className="mt-2 border-t border-line pt-2 text-[10px] leading-relaxed text-faint">
                {note}
              </p>
            )}
          </div>,
          document.body,
        )}
    </span>
  );
}

function PopoverRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="shrink-0 text-[10px] text-faint">{label}</dt>
      <dd className="mono max-w-[190px] truncate text-right text-[10px] text-muted" title={typeof value === 'string' ? value : undefined}>
        {value}
      </dd>
    </div>
  );
}
