import { useEffect, useId, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { focusableWithin } from '@/components/ui/Dialog';

export interface InspectorDrawerProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  eyebrow?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
}

/**
 * URL-driven right inspector (420px; full page below 900px). Focus-trapped,
 * Escape closes, scrim closes, and focus returns to the invoking row.
 */
export function InspectorDrawer({
  open,
  onClose,
  title,
  subtitle,
  eyebrow = zh.overlay.inspector,
  children,
  footer,
  className,
}: InspectorDrawerProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const baseId = useId();
  const titleId = `${baseId}-title`;

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const panel = panelRef.current;
    const focusTimer = window.setTimeout(() => {
      const first = focusableWithin(panel)[0] ?? panel;
      first?.focus();
    }, 0);

    const onKeyDown = (event: KeyboardEvent) => {
      // A nested modal (confirm dialog, palette) owns the keyboard while open.
      if (document.querySelector('[data-ops-modal="true"]')) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const nodes = focusableWithin(panelRef.current);
      if (nodes.length === 0) {
        event.preventDefault();
        panelRef.current?.focus();
        return;
      }
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      document.body.style.overflow = previousOverflow;
      document.removeEventListener('keydown', onKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [open]);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div className="fixed inset-0 z-[85]">
      <div
        className="overlay-scrim absolute inset-0"
        aria-hidden="true"
        onClick={() => onCloseRef.current()}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn(
          'absolute inset-y-0 right-0 flex w-full flex-col border-l border-line-strong bg-[var(--overlay-panel)] shadow-[var(--shadow-overlay)] animate-[ops-drawer-in_180ms_var(--ease)] focus-visible:outline-none min-[900px]:w-[420px]',
          className,
        )}
      >
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <div className="eyebrow">{eyebrow}</div>
            <h2
              id={titleId}
              className="mt-1 truncate text-[13px] font-semibold leading-tight text-ink"
            >
              {title}
            </h2>
            {subtitle && (
              <div className="mt-1 truncate text-[10.5px] text-muted">{subtitle}</div>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <span className="kbd hidden sm:inline-flex">Esc</span>
            <button
              type="button"
              onClick={() => onCloseRef.current()}
              aria-label={zh.common.close}
              title={zh.common.close}
              className="inline-flex size-6 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
            >
              <X size={14} strokeWidth={1.8} />
            </button>
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{children}</div>

        {footer && (
          <footer className="shrink-0 border-t border-line px-4 py-3">{footer}</footer>
        )}
      </div>
    </div>,
    document.body,
  );
}
