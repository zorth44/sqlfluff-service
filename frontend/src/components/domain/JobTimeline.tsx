import type { TimelinePhase, TimelinePhaseName } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';
import { formatDurationMs } from '@/lib/format';

export interface JobTimelineProps {
  phases: TimelinePhase[];
  onPhaseClick?: (phase: TimelinePhaseName) => void;
  className?: string;
}

const PHASE_ORDER: TimelinePhaseName[] = [
  'ACCEPTED',
  'EXPANDING',
  'PROCESSING',
  'FINALIZING',
  'TERMINAL',
];

const PHASE_LABEL: Record<TimelinePhaseName, string> = {
  ACCEPTED: zh.timeline.accepted,
  EXPANDING: zh.timeline.expanding,
  PROCESSING: zh.timeline.processing,
  FINALIZING: zh.timeline.finalizing,
  TERMINAL: zh.timeline.terminal,
};

const EMPTY_PHASE: Omit<TimelinePhase, 'phase'> = {
  started_at: null,
  ended_at: null,
  duration_ms: null,
  inferred: false,
};

/**
 * ACCEPTED → EXPANDING → PROCESSING → FINALIZING (ghost) → TERMINAL.
 * Hover reveals exact server timestamps; click filters tasks by that phase.
 */
export function JobTimeline({ phases, onPhaseClick, className }: JobTimelineProps) {
  const byPhase = new Map(phases.map((phase) => [phase.phase, phase]));
  const items = PHASE_ORDER.map((phase) => ({
    phase,
    data: byPhase.get(phase) ?? { phase, ...EMPTY_PHASE },
  }));

  return (
    <div className={cn('min-w-0', className)}>
      <div className="overflow-x-auto pb-0.5">
      <ol className="grid grid-cols-5 gap-0">
        {items.map(({ phase, data }) => {
          const started = Boolean(data.started_at);
          const active = started && !data.ended_at;
          const ghost = phase === 'FINALIZING';
          const title = started
            ? [
                PHASE_LABEL[phase],
                `${formatDateTime(data.started_at, { includeZone: true })} → ${
                  data.ended_at ? formatDateTime(data.ended_at, { includeZone: true }) : zh.timeline.active
                }`,
                data.duration_ms !== null ? formatDurationMs(data.duration_ms) : '—',
                data.inferred ? zh.timeline.inferred : null,
              ]
                .filter(Boolean)
                .join(' · ')
            : `${PHASE_LABEL[phase]} · ${zh.timeline.notReached}`;

          return (
            <li key={phase} className="relative min-w-0">
              <button
                type="button"
                title={title}
                disabled={!started || !onPhaseClick}
                onClick={() => onPhaseClick?.(phase)}
                className={cn(
                  'group relative block w-full pb-1 pl-0 pr-2 pt-4 text-left transition-opacity duration-[140ms]',
                  !started && 'opacity-55',
                  started && onPhaseClick && 'cursor-pointer hover:opacity-100',
                  !onPhaseClick && 'cursor-default',
                )}
              >
                <span
                  aria-hidden="true"
                  className="absolute left-0 right-0 top-[3px] h-px bg-line"
                />
                <span
                  aria-hidden="true"
                  className={cn(
                    'absolute left-0 top-0 z-10 size-[7px] rounded-full border',
                    started
                      ? ghost
                        ? 'border-accent bg-panel'
                        : 'border-accent bg-accent'
                      : 'border-line-strong bg-panel',
                    ghost && started && 'border-dashed',
                    active && 'shadow-[0_0_0_3px_var(--accent-soft)]',
                  )}
                />
                <span
                  className={cn(
                    'block truncate text-[11px]',
                    started ? 'text-ink' : 'text-faint',
                    ghost && started && 'text-muted',
                  )}
                >
                  {PHASE_LABEL[phase]}
                </span>
                <span className="mt-0.5 flex items-center gap-1">
                  <span className="mono tnum text-[10px] text-faint">
                    {started
                      ? data.duration_ms !== null
                        ? formatDurationMs(data.duration_ms)
                        : active
                          ? zh.timeline.active
                          : '—'
                      : zh.timeline.notReached}
                  </span>
                  {data.inferred && (
                    <span className="rounded-[2px] border border-line px-1 text-[10px] text-faint">
                      {zh.timeline.inferred}
                    </span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      </div>
      <p className="mt-2 text-[10px] text-faint">{zh.timeline.hoverHint}</p>
    </div>
  );
}
