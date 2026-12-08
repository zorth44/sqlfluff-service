import type { KeyboardEvent } from 'react';
import { HeartPulse } from 'lucide-react';
import type { FailureClass, WorkerInfo, WorkerState } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { clamp, formatDurationSec, formatInteger } from '@/lib/format';
import { Badge, taskStatusTone, workerStateTone, type BadgeTone } from '@/components/ui/Badge';

export interface WorkerCardProps {
  worker: WorkerInfo;
  topFailureClass?: FailureClass | string | null;
  onClick?: () => void;
  className?: string;
}

const STATE_COLOR: Record<WorkerState, string> = {
  active: 'var(--ok)',
  silent: 'var(--warn)',
  dead: 'var(--danger)',
  stopped: 'var(--text-faint)',
};

const FAILURE_TONE: Record<string, BadgeTone> = {
  PERMANENT: 'danger',
  LEASE_LOST: 'warn',
  TIMEOUT: 'warn',
  CANCELLED: 'muted',
  SKIPPED_INVALID_SQL: 'muted',
  INFRA: 'danger',
  UNKNOWN: 'neutral',
};

const DEATH_THRESHOLD_S = 600;
const CIRCUMFERENCE = 2 * Math.PI * 15;

export function WorkerCard({ worker, topFailureClass, onClick, className }: WorkerCardProps) {
  const color = STATE_COLOR[worker.state] ?? 'var(--text-faint)';
  const freshness = clamp(1 - worker.heartbeat_age_s / DEATH_THRESHOLD_S, 0, 1);
  const dash = `${freshness * CIRCUMFERENCE} ${CIRCUMFERENCE}`;
  const failureLabel = topFailureClass
    ? (zh.failureClass[topFailureClass as keyof typeof zh.failureClass] ?? zh.failureClass.UNKNOWN)
    : zh.failureClass.none;

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (!onClick) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      onClick();
    }
  };

  return (
    <article
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={onClick}
      onKeyDown={onKeyDown}
      className={cn(
        'panel p-3.5 transition-colors duration-[140ms]',
        onClick && 'cursor-pointer hover:border-line-strong',
        className,
      )}
    >
      <div className="flex items-start gap-3">
        <div
          className="relative size-9 shrink-0"
          role="img"
          aria-label={`${zh.workers.ringLabel} · ${worker.heartbeat_age_s}s`}
        >
          <svg viewBox="0 0 36 36" className="size-9 -rotate-90" aria-hidden="true">
            <circle
              cx="18"
              cy="18"
              r="15"
              fill="none"
              stroke="var(--line)"
              strokeWidth="2"
            />
            <circle
              cx="18"
              cy="18"
              r="15"
              fill="none"
              stroke={color}
              strokeWidth="2"
              strokeLinecap="round"
              strokeDasharray={dash}
            />
          </svg>
          <span className="absolute inset-0 flex items-center justify-center">
            <HeartPulse size={12} strokeWidth={1.8} style={{ color }} />
          </span>
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="mono truncate text-[11.5px] text-ink" title={worker.worker_id}>
              {worker.worker_id}
            </span>
            <Badge tone={workerStateTone(worker.state)} size="sm" dot>
              {zh.status.worker[worker.state]}
            </Badge>
          </div>
          <div className="mono mt-1 truncate text-[10px] text-faint">
            {worker.hostname} · pid {worker.pid}
          </div>
        </div>

        <div className="shrink-0 text-right">
          <div className="text-[10px] text-faint">{zh.workers.heartbeat}</div>
          <div
            className={cn(
              'tnum mt-0.5 text-[12px]',
              worker.state === 'dead'
                ? 'text-danger-ink'
                : worker.state === 'silent'
                  ? 'text-warn-ink'
                  : 'text-ink',
            )}
          >
            {formatDurationSec(worker.heartbeat_age_s)}
          </div>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-line pt-2">
        <span className="text-[10px] text-faint">{zh.workers.currentTasks}</span>
        <span className="tnum text-[11px] text-ink">
          {formatInteger(worker.current_task_count)}
          <span className="ml-1 text-[10px] text-faint">{zh.workers.activeTasks}</span>
        </span>
      </div>

      {worker.tasks.length > 0 && (
        <ul className="mt-2 space-y-1">
          {worker.tasks.slice(0, 3).map((task) => (
            <li key={task.task_id} className="flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className={cn(
                  'size-[5px] shrink-0 rounded-full',
                  taskStatusTone(task.status) === 'ok'
                    ? 'bg-ok'
                    : taskStatusTone(task.status) === 'danger'
                      ? 'bg-danger'
                      : 'bg-accent',
                )}
              />
              <span className="mono min-w-0 flex-1 truncate text-[10px] text-muted">
                {task.file_name ?? task.task_id}
              </span>
            </li>
          ))}
          {worker.tasks.length > 3 && (
            <li className="mono text-[10px] text-faint">+{worker.tasks.length - 3}</li>
          )}
        </ul>
      )}

      <div className="mt-2 flex items-center justify-between gap-2">
        <span className="text-[10px] text-faint">{zh.workers.topFailure}</span>
        <Badge
          tone={topFailureClass ? (FAILURE_TONE[topFailureClass] ?? 'neutral') : 'muted'}
          size="sm"
        >
          {failureLabel}
          {topFailureClass && (
            <span className="mono ml-1 text-[10px]">{topFailureClass}</span>
          )}
        </Badge>
      </div>

      <div className="mono mt-2 border-t border-line pt-1.5 text-[10px] tracking-[0.02em] text-faint">
        {zh.workers.thresholdNote}
        {worker.version ? ` · ${worker.version}` : ''}
      </div>
    </article>
  );
}
