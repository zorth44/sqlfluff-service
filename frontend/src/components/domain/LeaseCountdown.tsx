import { Timer } from 'lucide-react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';
import { EMPTY, formatDurationSec } from '@/lib/format';

export interface LeaseCountdownProps {
  /** Server-provided `lease_remaining_s`; never derived from timestamps. */
  seconds: number | null | undefined;
  /**
   * Task status when the caller has it. Completed tasks keep their expired
   * lease columns in the source database, so a lease must never render a
   * countdown unless the task is still `IN_PROGRESS`.
   */
  status?: string | null;
  label?: string;
  compact?: boolean;
  className?: string;
}

/**
 * CSS-only lease countdown. The numeric value is the server snapshot and does
 * not tick client-side; the hairline drains over the remaining duration as a
 * visual cue. Red under 15 s, amber under 60 s. Re-keyed when the server value
 * changes so the animation restarts from truth.
 */
export function LeaseCountdown({
  seconds,
  status,
  label,
  compact = false,
  className,
}: LeaseCountdownProps) {
  if (status !== undefined && status !== null && status !== 'IN_PROGRESS') {
    return <span className={cn('mono text-[10px] text-faint', className)}>{EMPTY}</span>;
  }

  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
    return <span className={cn('mono text-[10px] text-faint', className)}>{zh.lease.none}</span>;
  }

  if (seconds <= 0) {
    return (
      <span
        className={cn(
          'inline-flex items-center gap-1.5 rounded-[3px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-1.5 py-0.5 text-[10px] text-danger-ink',
          className,
        )}
        role="timer"
        aria-label={zh.lease.expired}
      >
        <Timer size={10} strokeWidth={1.9} />
        {zh.lease.expired}
      </span>
    );
  }

  const color =
    seconds <= 15 ? 'var(--danger)' : seconds <= 60 ? 'var(--warn)' : 'var(--accent)';
  const textColor =
    seconds <= 15 ? 'text-danger-ink' : seconds <= 60 ? 'text-warn-ink' : 'text-muted';

  return (
    <div
      className={cn('min-w-0', className)}
      role="timer"
      aria-label={zh.lease.aria(Math.round(seconds))}
      title={zh.lease.aria(Math.round(seconds))}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[10px] text-faint">{label ?? zh.lease.remaining}</span>
        <span className={cn('tnum shrink-0 text-[10.5px]', textColor)}>
          {formatDurationSec(seconds)}
        </span>
      </div>
      <div
        className="lease-track mt-1"
        style={{ width: compact ? 64 : undefined }}
        aria-hidden="true"
      >
        <div
          key={seconds}
          className="lease-fill"
          style={{
            animationDuration: `${Math.max(seconds, 0.4)}s`,
            backgroundColor: color,
          }}
        />
      </div>
    </div>
  );
}
