/**
 * Flow-module shared primitives.
 *
 * Small, presentation-only helpers used by Queue / Jobs / Failures. Nothing
 * here computes a duration from two timestamps: windows are filter anchors and
 * all latency values come from server-provided `*_ms` / `*_s` fields.
 */

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Check, ChevronDown, Filter } from 'lucide-react';
import { OpsApiError, type DownloadResult } from '@/api/client';
import { Input } from '@/components/ui/Input';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';

/* ------------------------------------------------------------------ */
/* Date window anchors                                                 */
/* ------------------------------------------------------------------ */

export const JOB_WINDOW_OPTIONS = ['7d', '14d', '31d'] as const;
export type WindowOption = (typeof JOB_WINDOW_OPTIONS)[number];

export const WINDOW_ITEMS: Array<{ value: WindowOption; label: string; title: string }> = [
  { value: '7d', label: '7d', title: '最近 7 天（服务端默认窗口）' },
  { value: '14d', label: '14d', title: '最近 14 天' },
  { value: '31d', label: '31d', title: '最近 31 天（服务端上限）' },
];

const WINDOW_DAYS: Record<WindowOption, number> = { '7d': 7, '14d': 14, '31d': 31 };

/**
 * `created_from` filter anchor. The API already defaults to the last 7 days,
 * so 7d remains implicit; wider windows anchor at UTC midnight. This is a
 * filter boundary, never a duration computed from two server timestamps.
 */
export function createdFromForWindow(window: WindowOption): string | undefined {
  if (window === '7d') return undefined;
  const now = new Date();
  const anchor = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - WINDOW_DAYS[window]);
  return new Date(anchor).toISOString();
}

/* ------------------------------------------------------------------ */
/* Filter controls                                                     */
/* ------------------------------------------------------------------ */

export function DebouncedTextInput({
  value,
  onCommit,
  placeholder,
  ariaLabel,
  mono = false,
  containerClassName,
  delayMs = 320,
}: {
  value: string;
  onCommit: (next: string) => void;
  placeholder: string;
  ariaLabel: string;
  mono?: boolean;
  containerClassName?: string;
  delayMs?: number;
}) {
  const [draft, setDraft] = useState(value);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  useEffect(() => {
    if (draft === value) return;
    const timer = window.setTimeout(() => onCommit(draft), delayMs);
    return () => window.clearTimeout(timer);
  }, [draft, value, onCommit, delayMs]);

  return (
    <Input
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={() => {
        if (draft !== value) onCommit(draft);
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        if (draft !== value) onCommit(draft);
      }}
      placeholder={placeholder}
      aria-label={ariaLabel}
      mono={mono}
      containerClassName={containerClassName}
    />
  );
}

export interface MultiSelectOption {
  value: string;
  label: string;
}

export interface MultiSelectProps {
  label: string;
  options: MultiSelectOption[];
  selected: string[];
  onChange: (next: string[]) => void;
  mono?: boolean;
  className?: string;
  menuWidthClassName?: string;
}

/** Checkbox popover used for repeatable query params (`status`, `failure_class`). */
export function MultiSelect({
  label,
  options,
  selected,
  onChange,
  mono = false,
  className,
  menuWidthClassName = 'w-[220px]',
}: MultiSelectProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (target && rootRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  const toggle = (value: string) => {
    onChange(
      selected.includes(value)
        ? selected.filter((item) => item !== value)
        : [...selected, value],
    );
  };

  return (
    <div ref={rootRef} className={cn('relative', className)}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((previous) => !previous)}
        className={cn(
          'inline-flex h-[30px] items-center gap-1.5 rounded-[4px] border px-2.5 text-[11.5px] transition-colors duration-[140ms]',
          open
            ? 'border-accent bg-panel text-ink'
            : 'border-line-strong bg-panel text-muted hover:border-[color-mix(in_srgb,var(--line-strong)_70%,var(--text-faint))] hover:text-ink',
        )}
      >
        <Filter size={11} strokeWidth={1.8} aria-hidden="true" />
        <span>{label}</span>
        {selected.length > 0 && (
          <span className="tnum rounded-[2px] bg-accent-soft px-1 text-[10px] font-medium text-accent-ink">
            {selected.length}
          </span>
        )}
        <ChevronDown
          size={11}
          strokeWidth={1.8}
          aria-hidden="true"
          className={cn('text-faint transition-transform duration-[140ms]', open && 'rotate-180')}
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-multiselectable="true"
          aria-label={label}
          className={cn(
            'overlay-panel absolute left-0 top-[calc(100%+4px)] z-40 animate-[ops-rise_var(--dur)_var(--ease)] p-1',
            menuWidthClassName,
          )}
        >
          <div className="max-h-64 overflow-y-auto">
            {options.map((option) => {
              const active = selected.includes(option.value);
              return (
                <button
                  key={option.value}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => toggle(option.value)}
                  className="flex w-full items-center gap-2 rounded-[3px] px-2 py-1.5 text-left text-[11.5px] text-muted transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      'flex size-3.5 shrink-0 items-center justify-center rounded-[2px] border',
                      active
                        ? 'border-accent bg-accent text-[var(--on-accent)]'
                        : 'border-line-strong bg-panel',
                    )}
                  >
                    {active && <Check size={9} strokeWidth={3} />}
                  </span>
                  <span className={cn('min-w-0 flex-1 truncate', mono && 'mono text-[11px]')}>
                    {option.label}
                  </span>
                </button>
              );
            })}
          </div>
          <div className="mt-1 flex items-center justify-between border-t border-line px-2 pb-0.5 pt-1">
            <span className="mono text-[10px] text-faint">
              {selected.length}/{options.length}
            </span>
            <button
              type="button"
              onClick={() => onChange([])}
              className="text-[10px] text-faint underline-offset-2 transition-colors hover:text-ink hover:underline"
            >
              {zh.common.clear}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  title?: string;
}

/** Compact segmented control (date windows, density, worker state). */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
  className,
}: {
  value: T;
  options: ReadonlyArray<SegmentedOption<T>>;
  onChange: (next: T) => void;
  ariaLabel?: string;
  className?: string;
}) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={cn(
        'inline-flex items-center gap-0.5 rounded-[4px] border border-line bg-panel2 p-0.5',
        className,
      )}
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            title={option.title}
            onClick={() => onChange(option.value)}
            className={cn(
              'h-[22px] select-none rounded-[2px] px-2 text-[10.5px] transition-colors duration-[140ms]',
              active
                ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
                : 'text-faint hover:text-ink',
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export interface ToggleChipProps {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
  title?: string;
  disabled?: boolean;
}

/** Boolean filter pill (`only_problematic`, `retryable_only`). */
export function ToggleChip({ active, onClick, children, title, disabled = false }: ToggleChipProps) {
  return (
    <button
      type="button"
      aria-pressed={active}
      title={title}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        'inline-flex h-[30px] items-center gap-1.5 rounded-[4px] border px-2 text-[11px] transition-colors duration-[140ms] disabled:cursor-not-allowed disabled:opacity-50',
        active
          ? 'border-[color-mix(in_srgb,var(--accent)_40%,transparent)] bg-accent-soft text-accent-ink'
          : 'border-line-strong bg-panel text-muted hover:text-ink',
      )}
    >
      {active && <Check size={10} strokeWidth={2.6} aria-hidden="true" />}
      {children}
    </button>
  );
}

/* ------------------------------------------------------------------ */
/* Errors and exports                                                  */
/* ------------------------------------------------------------------ */

/** Human Chinese message for an API/network/export error. */
export function describeError(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = (zh.errors as unknown as Record<string, string>)[error.code];
    return known ?? error.message;
  }
  if (error instanceof Error) return error.message;
  return zh.errors.INTERNAL;
}

/**
 * The HTML export has a known upstream failure mode: HTTP 200 with a JSON
 * error body. `apiDownload` faithfully returns that blob; detect it here and
 * surface the parsed error message instead of saving a bogus `.html` file.
 */
export async function ensureDownload(result: DownloadResult): Promise<DownloadResult> {
  const contentType = result.contentType ?? '';
  if (!contentType.includes('application/json')) return result;
  let message: string = zh.errors.EXPORT_GENERATION_FAILED;
  try {
    const text = await result.blob.text();
    const parsed = JSON.parse(text) as { error?: { message?: string } };
    if (parsed.error?.message) message = parsed.error.message;
  } catch {
    // keep the canonical export error copy
  }
  throw new Error(message);
}

/* ------------------------------------------------------------------ */
/* Error signature normalization                                       */
/* ------------------------------------------------------------------ */

const UUID_RE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;

/**
 * Client-side mirror of the service's `normalize_error` for matching the
 * top-errors panel against already-loaded failure rows. UUIDs, numbers and
 * placeholder-shaped tokens are collapsed so `<n>`, `<uuid>`-style server
 * placeholders still match raw values before normalization.
 */
export function normalizeErrorSignature(message: string | null | undefined): string {
  if (!message) return '';
  return message
    .replace(UUID_RE, '<var>')
    .replace(/<[^>]{0,24}>/g, '<var>')
    .replace(/\{[^}]{0,24}\}/g, '<var>')
    .replace(/\b\d+(?:\.\d+)?\b/g, '<var>')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}
