import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/lib/cn';
import type { JobStatus, TaskStatus, WorkerState } from '@/api/types';
import { SEVERITY_META, toSeverityCode } from '@/lib/severity';
import type { SeverityCode } from '@/lib/severity';

export type BadgeTone = 'neutral' | 'accent' | 'ok' | 'warn' | 'danger' | 'muted';

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: 'border-line-strong bg-panel2 text-muted',
  accent: 'border-[color-mix(in_srgb,var(--accent)_32%,transparent)] bg-accent-soft text-accent-ink',
  ok: 'border-[color-mix(in_srgb,var(--ok)_32%,transparent)] bg-ok-soft text-ok-ink',
  warn: 'border-[color-mix(in_srgb,var(--warn)_34%,transparent)] bg-warn-soft text-warn-ink',
  danger: 'border-[color-mix(in_srgb,var(--danger)_34%,transparent)] bg-danger-soft text-danger-ink',
  muted: 'border-line bg-transparent text-faint',
};

const TONE_DOTS: Record<BadgeTone, string> = {
  neutral: 'var(--text-faint)',
  accent: 'var(--accent)',
  ok: 'var(--ok)',
  warn: 'var(--warn)',
  danger: 'var(--danger)',
  muted: 'var(--text-faint)',
};

export interface BadgeProps extends Omit<HTMLAttributes<HTMLSpanElement>, 'children'> {
  children?: ReactNode;
  tone?: BadgeTone;
  /** Severity overrides tone and adds the canonical hatch for UNKNOWN. */
  severity?: SeverityCode | string | null;
  dot?: boolean;
  mono?: boolean;
  size?: 'sm' | 'md';
  icon?: ReactNode;
}

export function Badge({
  tone = 'neutral',
  severity,
  dot = false,
  mono = false,
  size = 'md',
  icon,
  className,
  children,
  style,
  ...rest
}: BadgeProps) {
  const severityMeta = severity !== undefined && severity !== null ? SEVERITY_META[toSeverityCode(severity)] : null;

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-[3px] border font-medium leading-none whitespace-nowrap',
        size === 'sm' ? 'h-[17px] px-1 text-[10px]' : 'h-[20px] px-1.5 text-[11px]',
        !severityMeta && TONE_CLASSES[tone],
        severityMeta?.hatched && 'hatch',
        className,
      )}
      style={
        severityMeta
          ? {
              color: severityMeta.ink,
              backgroundColor: severityMeta.soft,
              borderColor: `color-mix(in srgb, ${severityMeta.color} 34%, transparent)`,
              ...style,
            }
          : style
      }
      {...rest}
    >
      {dot && (
        <span
          aria-hidden="true"
          className="size-[5px] shrink-0 rounded-full"
          style={{ backgroundColor: severityMeta ? severityMeta.color : TONE_DOTS[tone] }}
        />
      )}
      {icon}
      {mono ? <span className="mono text-[0.95em]">{children}</span> : children}
    </span>
  );
}

const JOB_TONE: Record<JobStatus, BadgeTone> = {
  ACCEPTED: 'neutral',
  EXPANDING: 'accent',
  PROCESSING: 'accent',
  COMPLETED: 'ok',
  PARTIALLY_COMPLETED: 'warn',
  FAILED: 'danger',
};

const TASK_TONE: Record<TaskStatus, BadgeTone> = {
  PENDING: 'neutral',
  IN_PROGRESS: 'accent',
  SUCCESS: 'ok',
  FAILURE: 'danger',
};

const WORKER_TONE: Record<WorkerState, BadgeTone> = {
  active: 'ok',
  silent: 'warn',
  dead: 'danger',
  stopped: 'muted',
};

export function jobStatusTone(status: JobStatus): BadgeTone {
  return JOB_TONE[status] ?? 'neutral';
}

export function taskStatusTone(status: TaskStatus): BadgeTone {
  return TASK_TONE[status] ?? 'neutral';
}

export function workerStateTone(state: WorkerState): BadgeTone {
  return WORKER_TONE[state] ?? 'neutral';
}
