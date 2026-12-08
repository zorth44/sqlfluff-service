import { useMemo, useState } from 'react';
import { ChevronDown, Layers } from 'lucide-react';
import type { LaneId, QueueLane, QueueLaneSample, QueueSummary } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDurationSec, formatInteger, formatDurationMs } from '@/lib/format';
import { Sparkline } from '@/components/charts/Sparkline';
import { EmptyState } from '@/components/ui/EmptyState';

export interface QueueLanesProps {
  summary?: QueueSummary | null;
  lanes?: QueueLane[] | null;
  onLaneClick?: (lane: LaneId) => void;
  onSampleClick?: (task: QueueLaneSample) => void;
  className?: string;
}

interface LaneMeta {
  label: string;
  hint: string;
  color: string;
}

const LANE_META: Record<LaneId, LaneMeta> = {
  claimable: { label: zh.lanes.claimable, hint: zh.lanes.claimableHint, color: 'var(--ok)' },
  backoff: { label: zh.lanes.backoff, hint: zh.lanes.backoffHint, color: 'var(--warn)' },
  running: { label: zh.lanes.running, hint: zh.lanes.runningHint, color: 'var(--accent)' },
  expired_lease: { label: zh.lanes.expired, hint: zh.lanes.expiredHint, color: 'var(--sev-critical)' },
  null_lease: { label: zh.lanes.nullLease, hint: zh.lanes.nullLeaseHint, color: 'var(--sev-blocker)' },
};

const LANE_ORDER: LaneId[] = ['claimable', 'backoff', 'running', 'expired_lease', 'null_lease'];

function laneFromSummary(summary: QueueSummary | null | undefined, id: LaneId): QueueLane {
  const count =
    id === 'claimable'
      ? summary?.claimable
      : id === 'backoff'
        ? summary?.backoff
        : id === 'running'
          ? summary?.running
          : id === 'expired_lease'
            ? summary?.expired_lease
            : summary?.null_lease;
  return {
    id,
    count: count ?? 0,
    p50_age_s: null,
    p95_age_s: null,
    claim_rate_60s: id === 'claimable' ? (summary?.claim_rate_60s ?? null) : null,
    claim_rate_pulse_60s: null,
    samples: [],
  };
}

/**
 * Five queue bands in claim-semantics order. Counts come from the summary;
 * percentile ages, wave pulses, and sample rows degrade honestly to em-dashes
 * when the lane endpoint has not supplied them.
 */
export function QueueLanes({ summary, lanes, onLaneClick, onSampleClick, className }: QueueLanesProps) {
  const [expanded, setExpanded] = useState<LaneId | null>(null);

  const resolved = useMemo<QueueLane[]>(() => {
    const provided = new Map((lanes ?? []).map((lane) => [lane.id, lane]));
    return LANE_ORDER.map((id) => provided.get(id) ?? laneFromSummary(summary, id));
  }, [lanes, summary]);

  return (
    <div className={cn('queue-lanes', className)}>
      <div className="queue-lanes-grid">
      {resolved.map((lane) => {
        const meta = LANE_META[lane.id];
        const isExpanded = expanded === lane.id;
        return (
          <article
            key={lane.id}
            className="panel relative flex min-w-0 flex-col overflow-hidden"
            aria-label={meta.label}
          >
            <span
              aria-hidden="true"
              className="absolute inset-x-0 top-0 h-[2px]"
              style={{ backgroundColor: meta.color }}
            />
            <div className="p-3 pt-3.5">
              <div className="flex items-start justify-between gap-2">
                <button
                  type="button"
                  onClick={() => onLaneClick?.(lane.id)}
                  className="group min-w-0 text-left"
                  title={meta.hint}
                >
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11.5px] font-medium text-ink">{meta.label}</span>
                  </div>
                  <div className="mt-1.5 tnum text-[24px] font-medium leading-none tracking-[-0.02em] text-ink">
                    {formatInteger(lane.count)}
                  </div>
                </button>

                {lane.claim_rate_pulse_60s && lane.claim_rate_pulse_60s.length > 1 && (
                  <div className="w-14 shrink-0 opacity-90">
                    <Sparkline
                      data={lane.claim_rate_pulse_60s}
                      height={18}
                      color={meta.color}
                      fill={false}
                      ariaLabel={`${meta.label} · ${zh.lanes.claimRate}`}
                    />
                  </div>
                )}
              </div>

              <p className="mt-2 line-clamp-2 min-h-[28px] text-[10px] leading-snug text-faint">
                {meta.hint}
              </p>

              <div className="mt-2.5 grid grid-cols-2 gap-1.5 border-t border-line pt-2">
                <div>
                  <div className="text-[10px] text-faint">{zh.lanes.p50}</div>
                  <div className="tnum mt-0.5 text-[11px] text-muted">
                    {formatDurationSec(lane.p50_age_s)}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] text-faint">{zh.lanes.p95}</div>
                  <div className="tnum mt-0.5 text-[11px] text-muted">
                    {formatDurationSec(lane.p95_age_s)}
                  </div>
                </div>
              </div>

              {lane.claim_rate_60s !== null && lane.claim_rate_60s !== undefined && (
                <div className="mt-1.5 flex items-center justify-between text-[10px] text-faint">
                  <span>{zh.lanes.claimRate}</span>
                  <span className="tnum text-[10px] text-muted">
                    {lane.claim_rate_60s.toFixed(1)}/s
                  </span>
                </div>
              )}
            </div>

            <div className="mt-auto border-t border-line">
              <button
                type="button"
                onClick={() => setExpanded(isExpanded ? null : lane.id)}
                aria-expanded={isExpanded}
                className="flex h-7 w-full items-center justify-between px-3 text-[10px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-muted"
              >
                <span className="inline-flex items-center gap-1.5">
                  <Layers size={10} strokeWidth={1.8} />
                  {zh.lanes.samples}
                  <span className="mono text-[10px] text-faint">{lane.samples.length}</span>
                </span>
                <ChevronDown
                  size={11}
                  strokeWidth={1.8}
                  className={cn('transition-transform duration-[140ms]', isExpanded && 'rotate-180')}
                />
              </button>

              {isExpanded && (
                <div className="border-t border-line">
                  {lane.samples.length === 0 ? (
                    <div className="px-3 py-2 text-[10px] text-faint">{zh.lanes.noSamples}</div>
                  ) : (
                    <ul className="max-h-40 overflow-y-auto">
                      {lane.samples.map((sample) => (
                        <li key={sample.task_id} className="border-b border-line last:border-b-0">
                          <button
                            type="button"
                            onClick={() => onSampleClick?.(sample)}
                            className="flex w-full items-center gap-2 px-3 py-1.5 text-left transition-colors duration-[140ms] hover:bg-panel2"
                          >
                            <span className="mono min-w-0 flex-1 truncate text-[10px] text-muted">
                              {sample.task_id}
                            </span>
                            <span className="tnum shrink-0 text-[10px] text-faint">
                              {sampleMeta(sample)}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </article>
        );
      })}
      {resolved.length === 0 && <EmptyState compact className="col-span-full" />}
      </div>
    </div>
  );
}

function sampleMeta(sample: QueueLaneSample): string {
  if (sample.queue_wait_ms !== null && sample.queue_wait_ms !== undefined) {
    return formatDurationMs(sample.queue_wait_ms);
  }
  if (sample.next_attempt_in_s !== null && sample.next_attempt_in_s !== undefined) {
    return formatDurationSec(sample.next_attempt_in_s);
  }
  if (sample.lease_remaining_s !== null && sample.lease_remaining_s !== undefined) {
    return formatDurationSec(sample.lease_remaining_s);
  }
  if (sample.created_age_s !== null && sample.created_age_s !== undefined) {
    return formatDurationSec(sample.created_age_s);
  }
  return '—';
}
