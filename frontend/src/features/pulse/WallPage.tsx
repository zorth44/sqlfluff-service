import { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, HeartPulse, Layers, ShieldCheck } from 'lucide-react';
import { usePulseOverview, useQueueLanes, useWorkers } from '@/api/queries';
import type { AlertItem, InstanceStatus, WorkerState } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Skeleton } from '@/components/ui/Skeleton';
import { QueueLanes } from '@/components/domain/QueueLanes';
import { WorkerCard } from '@/components/domain/WorkerCard';
import { WallLayout } from '@/components/shell/WallLayout';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { EMPTY, formatDurationSec, formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { alertColor, alertWeight, deriveQueueAlerts, mergeAlerts } from './queueAlerts';

const INSTANCE_COLOR: Record<InstanceStatus, string> = {
  healthy: 'var(--ok)',
  warning: 'var(--warn)',
  unhealthy: 'var(--danger)',
  unreachable: 'var(--text-faint)',
};

const WORKER_ORDER: Record<WorkerState, number> = {
  dead: 0,
  silent: 1,
  active: 2,
  stopped: 3,
};

const WORKER_COLOR: Record<WorkerState, string> = {
  active: 'var(--ok)',
  silent: 'var(--warn)',
  dead: 'var(--danger)',
  stopped: 'var(--text-faint)',
};

function WallStat({
  label,
  value,
  color,
  compact = false,
}: {
  label: string;
  value: string;
  color: string;
  compact?: boolean;
}) {
  return (
    <div className="min-w-0">
      <div className="wall-label truncate">{label}</div>
      <div
        className={cn('wall-kpi mt-2 truncate', compact && 'text-[30px]')}
        style={{ color }}
        title={value}
      >
        {value}
      </div>
    </div>
  );
}

export default function WallPage() {
  const navigate = useNavigate();
  const overview = usePulseOverview();
  const lanesQuery = useQueueLanes();
  const workersQuery = useWorkers();

  const data = overview.data;
  const queue = data?.queue ?? null;

  const fleet = useMemo(() => {
    const counts: Record<WorkerState, number> = { active: 0, silent: 0, dead: 0, stopped: 0 };
    const items = workersQuery.data?.items ?? [];
    if (items.length > 0) {
      for (const worker of items) counts[worker.state] += 1;
      return { counts, total: items.length };
    }
    counts.active = data?.workers?.active ?? 0;
    counts.silent = data?.workers?.silent ?? 0;
    counts.dead = data?.workers?.dead ?? 0;
    counts.stopped = data?.workers?.stopped ?? 0;
    return {
      counts,
      total: data?.workers?.total ?? counts.active + counts.silent + counts.dead + counts.stopped,
    };
  }, [workersQuery.data?.items, data?.workers]);

  const workerItems = useMemo(
    () =>
      [...(workersQuery.data?.items ?? [])].sort(
        (a, b) => WORKER_ORDER[a.state] - WORKER_ORDER[b.state],
      ),
    [workersQuery.data?.items],
  );

  const alerts = useMemo(
    () =>
      mergeAlerts(deriveQueueAlerts(queue, data?.workers), data?.alerts ?? []).sort(
        (a, b) => alertWeight(a.severity) - alertWeight(b.severity),
      ),
    [queue, data?.workers, data?.alerts],
  );

  const instances = data?.instances ?? [];
  const claimRate = queue?.claim_rate_60s;

  const openAlert = (alert: AlertItem) => {
    navigate(alert.href && alert.href.startsWith('/') ? alert.href : '/queue');
  };

  return (
    <WallLayout title="核验脉冲大屏" subtitle="QUEUE · WORKERS · ALERTS">
      <section className="flex min-h-0 min-w-0 flex-col gap-4" aria-label="队列遥测">
        <div className="panel p-4">
          <div className="flex items-start justify-between gap-3">
            <span className="wall-label inline-flex items-center gap-2">
              <Layers size={12} strokeWidth={1.9} aria-hidden="true" />
              队列压力 · QUEUE PRESSURE
            </span>
            <div className="flex items-center gap-2">
              {data?.degraded && (
                <Badge tone="warn" size="sm">
                  降级
                </Badge>
              )}
              <FreshnessBadge freshness={data?.freshness ?? null} stale={overview.isError} />
            </div>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-3">
            <WallStat
              label={zh.lanes.claimable}
              value={formatInteger(queue?.claimable)}
              color="var(--ok)"
            />
            <WallStat
              label="待处理总量"
              value={formatInteger(queue?.pending_total)}
              color="var(--accent)"
            />
            <WallStat
              label={zh.lanes.oldestPending}
              value={formatDurationSec(queue?.oldest_pending_age_s)}
              color={
                (queue?.oldest_pending_age_s ?? 0) > 300 ? 'var(--warn)' : 'var(--text)'
              }
              compact
            />
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-2 text-[10px] text-faint">
            <span>
              {zh.lanes.running}{' '}
              <span className="tnum text-muted">{formatInteger(queue?.running)}</span>
            </span>
            <span>
              {zh.lanes.expired}{' '}
              <span className="tnum text-muted">{formatInteger(queue?.expired_lease)}</span>
            </span>
            <span>
              {zh.lanes.nullLease}{' '}
              <span className="tnum text-muted">{formatInteger(queue?.null_lease)}</span>
            </span>
            <span className="mono ml-auto">
              {typeof claimRate === 'number' ? `${claimRate.toFixed(1)} claim/s` : EMPTY}
            </span>
          </div>
        </div>

        <div className="panel flex min-h-0 flex-1 flex-col p-4">
          <div className="flex items-center justify-between gap-3">
            <span className="wall-label">队列五段 · LANES</span>
            <span className="mono text-[10px] text-faint">
              {lanesQuery.data?.as_of ? `as_of ${formatDateTime(lanesQuery.data.as_of)}` : EMPTY}
            </span>
          </div>
          <div className="mt-2 min-h-0 flex-1 overflow-y-auto pr-1">
            {overview.isLoading && !data ? (
              <div className="grid gap-2 sm:grid-cols-2">
                {Array.from({ length: 4 }, (_, index) => (
                  <Skeleton key={index} className="h-36 w-full" />
                ))}
              </div>
            ) : overview.isError && !data && !lanesQuery.data ? (
              <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2.5 text-[11px] leading-relaxed text-warn-ink">
                队列遥测不可用：/pulse/overview 与 /queue/lanes 均未返回数据。
              </div>
            ) : (
              <QueueLanes
                summary={queue}
                lanes={lanesQuery.data?.lanes}
                onLaneClick={() => navigate('/queue')}
                onSampleClick={(sample) => navigate(`/jobs/${encodeURIComponent(sample.job_id)}`)}
              />
            )}
          </div>
        </div>
      </section>

      <section className="flex min-h-0 min-w-0 flex-col gap-4" aria-label="Worker 舰队">
        <div className="panel p-4">
          <div className="flex items-start justify-between gap-3">
            <span className="wall-label inline-flex items-center gap-2">
              <HeartPulse size={12} strokeWidth={1.9} aria-hidden="true" />
              Worker 舰队脉搏 · FLEET PULSE
            </span>
            <FreshnessBadge freshness={workersQuery.data?.freshness ?? null} />
          </div>
          <div className="mt-3 grid grid-cols-4 gap-2">
            {(['active', 'silent', 'dead', 'stopped'] as const).map((state) => (
              <WallStat
                key={state}
                label={zh.status.worker[state]}
                value={formatInteger(fleet.counts[state])}
                color={WORKER_COLOR[state]}
              />
            ))}
          </div>
          <div className="mono mt-2 border-t border-line pt-2 text-[10px] tracking-[0.02em] text-faint">
            active ≤ 90s · silent 90–600s · dead &gt; 600s · stopped
          </div>
        </div>

        <div className="panel flex min-h-0 flex-1 flex-col p-3">
          <div className="mb-2 flex items-center justify-between gap-3 px-1">
            <span className="wall-label">心跳与当前任务</span>
            <span className="mono text-[10px] text-faint">{fleet.total} 注册</span>
          </div>
          {workersQuery.isLoading && !workersQuery.data ? (
            <div className="space-y-2">
              {Array.from({ length: 3 }, (_, index) => (
                <Skeleton key={index} className="h-32 w-full" />
              ))}
            </div>
          ) : workersQuery.isError && !workersQuery.data ? (
            <div className="flex flex-1 items-center justify-center px-4 text-center">
              <div>
                <div className="text-[11.5px] text-warn-ink">Worker 注册表不可用</div>
                <div className="mt-1 text-[10px] text-faint">顶部计数来自 /pulse/overview 快照。</div>
              </div>
            </div>
          ) : workerItems.length === 0 ? (
            <div className="flex flex-1 items-center justify-center px-4 text-center">
              <div>
                <div className="text-[12px] text-muted">{zh.workers.noWorkers}</div>
                <div className="mono mt-1 text-[10px] text-faint">heartbeat_age_s unavailable</div>
              </div>
            </div>
          ) : (
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-1">
              {workerItems.map((worker) => (
                <WorkerCard key={worker.worker_id} worker={worker} />
              ))}
            </div>
          )}
        </div>
      </section>

      <section className="flex min-h-0 min-w-0 flex-col gap-4" aria-label="告警与实例">
        <div className="panel flex min-h-0 flex-1 flex-col p-4">
          <div className="flex items-start justify-between gap-3">
            <span className="wall-label inline-flex items-center gap-2">
              <AlertTriangle size={12} strokeWidth={1.9} aria-hidden="true" />
              活动告警 · ACTIVE ALERTS
            </span>
            <Badge
              tone={overview.isError && !data ? 'warn' : alerts.length > 0 ? 'warn' : 'ok'}
              size="sm"
              dot
            >
              {overview.isError && !data
                ? '未知'
                : alerts.length > 0
                  ? `${alerts.length} 条`
                  : '正常'}
            </Badge>
          </div>

          <div className="mt-3 min-h-0 flex-1 overflow-y-auto">
            {overview.isError && !data ? (
              <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2.5 text-[11.5px] leading-relaxed text-warn-ink">
                无法判定活动告警：/pulse/overview 当前不可用。
              </div>
            ) : alerts.length === 0 ? (
              <div className="flex items-start gap-2.5 rounded-[4px] border border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft px-3 py-3">
                <CheckCircle2
                  size={15}
                  strokeWidth={1.9}
                  className="mt-px shrink-0 text-ok-ink"
                  aria-hidden="true"
                />
                <div>
                  <div className="text-[12px] font-medium text-ok-ink">无活动告警</div>
                  <div className="mt-1 text-[10.5px] leading-relaxed text-muted">
                    队列阈值、Worker 心跳与租约均正常。
                  </div>
                </div>
              </div>
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {alerts.map((alert) => (
                  <li key={alert.id} className="border-b border-line last:border-b-0">
                    <button
                      type="button"
                      onClick={() => openAlert(alert)}
                      title={alert.detail ?? alert.title}
                      className="flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
                    >
                      <span
                        aria-hidden="true"
                        className="mt-[6px] size-[7px] shrink-0 rounded-full"
                        style={{ backgroundColor: alertColor(alert.severity) }}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block text-[12px] leading-snug text-ink">{alert.title}</span>
                        {alert.detail && (
                          <span className="mt-0.5 block text-[10.5px] leading-relaxed text-faint">
                            {alert.detail}
                          </span>
                        )}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <p className="mono mt-2 border-t border-line pt-2 text-[9.5px] leading-relaxed text-faint">
            pending_total &gt; 500 · oldest_pending_age_s &gt; 300 · active_workers = 0 · expired/null lease &gt; 0
          </p>
        </div>

        <div className="panel p-4">
          <div className="flex items-start justify-between gap-3">
            <span className="wall-label inline-flex items-center gap-2">
              <ShieldCheck size={12} strokeWidth={1.9} aria-hidden="true" />
              实例健康 · INSTANCES
            </span>
            <span className="mono text-[10px] text-faint">{instances.length} 目标</span>
          </div>
          <div className="mt-2">
            {overview.isError && !data ? (
              <div className="text-[11px] text-warn-ink">遥测不可用，无法读取实例状态。</div>
            ) : instances.length === 0 ? (
              <div className="text-[11px] text-faint">未配置实例</div>
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {instances.map((instance) => {
                  const color = INSTANCE_COLOR[instance.overall_status];
                  const hollow = instance.overall_status === 'unreachable';
                  return (
                    <li key={instance.target_id} className="border-b border-line last:border-b-0">
                      <button
                        type="button"
                        onClick={() => navigate('/instances')}
                        className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
                      >
                        <span
                          aria-hidden="true"
                          className="size-[7px] shrink-0 rounded-full"
                          style={
                            hollow
                              ? { border: `1px solid ${color}` }
                              : {
                                  backgroundColor: color,
                                  boxShadow: `0 0 0 2px color-mix(in srgb, ${color} 16%, transparent)`,
                                }
                          }
                        />
                        <span className="min-w-0 flex-1 truncate text-[11.5px] text-ink">
                          {instance.name}
                        </span>
                        <span className="shrink-0 text-[10px] text-faint">
                          {zh.instanceStatus[instance.overall_status]}
                        </span>
                        <span className="tnum mono w-14 shrink-0 text-right text-[10px] text-muted">
                          {instance.response_ms !== null ? `${instance.response_ms}ms` : EMPTY}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
          <div className="mono mt-2 flex items-center justify-between border-t border-line pt-2 text-[9.5px] text-faint">
            <span>{zh.wall.hint}</span>
            <span>{data?.as_of ? formatDateTime(data.as_of) : EMPTY}</span>
          </div>
        </div>
      </section>
    </WallLayout>
  );
}
