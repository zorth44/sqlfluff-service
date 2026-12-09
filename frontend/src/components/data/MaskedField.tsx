import { useState } from 'react';
import { Check, Copy, Lock } from 'lucide-react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';
import { copyText } from '@/lib/clipboard';

export interface MaskedFieldProps {
  value?: string | null;
  masked?: boolean;
  label?: string;
  multiline?: boolean;
  copyable?: boolean;
  compact?: boolean;
  className?: string;
}

/**
 * Viewer-safe text field. When `masked` (or the server returned null), renders
 * a dotted placeholder with a lock and the reason tooltip. Never assumes a
 * hidden value can be reconstructed client-side.
 */
export function MaskedField({
  value,
  masked = false,
  label,
  multiline = false,
  copyable = true,
  compact = false,
  className,
}: MaskedFieldProps) {
  const [copied, setCopied] = useState(false);
  const isMasked = masked;
  const isAbsent = value === null || value === undefined;

  const onCopy = async () => {
    if (!value) return;
    const ok = await copyText(value);
    if (!ok) return;
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1_400);
  };

  return (
    <div className={cn('min-w-0', className)}>
      {label && <div className="eyebrow mb-1">{label}</div>}
      {isMasked ? (
        <span
          className="inline-flex items-center gap-1.5 text-faint"
          title={zh.masked.hidden}
          aria-label={zh.masked.hidden}
        >
          <Lock size={11} strokeWidth={1.8} aria-hidden="true" />
          <span className={cn('mask-dots mono', compact ? 'text-[10px]' : 'text-[11px]')}>
            ······
          </span>
          <span className="sr-only">{zh.masked.reason}</span>
        </span>
      ) : isAbsent ? (
        <span className="text-[11px] text-faint">—</span>
      ) : multiline ? (
        <div className="group relative">
          <pre
            className={cn(
              'panel-inset mono overflow-x-auto whitespace-pre-wrap break-words p-2.5 text-[11.5px] leading-relaxed text-muted',
              compact && 'p-2 text-[10.5px]',
            )}
          >
            {value}
          </pre>
          {copyable && value && (
            <button
              type="button"
              onClick={() => void onCopy()}
              title={copied ? zh.common.copied : zh.common.copy}
              aria-label={copied ? zh.common.copied : zh.common.copy}
              className="absolute right-1.5 top-1.5 inline-flex size-6 items-center justify-center rounded-[3px] border border-line bg-panel text-faint opacity-0 transition-opacity duration-[140ms] hover:text-ink focus-visible:opacity-100 group-hover:opacity-100"
            >
              {copied ? <Check size={11} /> : <Copy size={11} />}
            </button>
          )}
        </div>
      ) : (
        <span className="group inline-flex max-w-full items-center gap-1.5">
          <code
            className={cn(
              'mono truncate rounded-[3px] bg-[color-mix(in_srgb,var(--panel-2)_65%,transparent)] px-1.5 py-0.5 text-[11px] text-muted',
              compact && 'text-[10px]',
            )}
            title={value ?? undefined}
          >
            {value}
          </code>
          {copyable && value && (
            <button
              type="button"
              onClick={() => void onCopy()}
              title={copied ? zh.common.copied : zh.common.copy}
              aria-label={copied ? zh.common.copied : zh.common.copy}
              className="inline-flex size-5 shrink-0 items-center justify-center rounded-[3px] text-faint opacity-0 transition-opacity duration-[140ms] hover:bg-panel2 hover:text-ink focus-visible:opacity-100 group-hover:opacity-100"
            >
              {copied ? <Check size={10} /> : <Copy size={10} />}
            </button>
          )}
        </span>
      )}
    </div>
  );
}
