import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, HeartPulse, Layers, RefreshCw, Timer, Users } from 'lucide-react';
import {
  useQueueLanes,
  useQueueSummary,
  useQueueThroughput,
  useWorkers,
} from '@/api/queries';
import type { WorkerState } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { Sparkline } from '@/components/charts/Sparkline';
import { LeaseCountdown } from '@/components/domain/LeaseCountdown';
import { QueueLanes } from '@/components/domain/QueueLanes';
import { WorkerCard } from '@/components/domain/WorkerCard';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import {
  EMPTY,
  formatDurationSec,
  formatInteger,
  formatRatio,
} from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { describeError } from './shared';

interface LeaseWatchItem {
  task_id: string;
  job_id: string;
  worker_id: string | null;
  lease_remaining_s: number | null | undefined;
}

const WORKER_FILTERS: Array<{ value: 'all' | WorkerState; label: string }> = [
  { value: 'all', label: '全部' },
  { value: 'active', label: zh.status.worker.active },
  { value: 'silent', label: zh.status.worker.silent },
  { value: 'dead', label: zh.status.worker.dead },
  { value: 'stopped', label: zh.status.worker.stopped },
];

const WORKER_STATE_COLOR: Record<WorkerState, string> = {
  active: 'var(--ok)',
  silent: 'var(--warn)',
  dead: 'var(--danger)',
  stopped: 'var(--text-faint)',
};

function QueueStat({
  label,
  value,
  hint,
  color,
}: {
  label: string;
  value: string;
  hint: string;
  color: string;
}) {
  return (
    <article className="panel relative min-w-0 overflow-hidden px-3 pb-2.5 pt-3">
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-px"
        style={{ backgroundColor: color, opacity: 0.72 }}
      />
      <div className="eyebrow truncate">{label}</div>
      <div className="tnum mt-1.5 text-[20px] font-medium leading-none tracking-[-0.02em] text-ink">
        {value}
      </div>
      <div className="mt-1 truncate text-[10px] text-faint" title={hint}>
        {hint}
      </div>
    </article>
  );
}

export default function QueuePage() {
  const navigate = useNavigate();
  const summaryQuery = useQueueSummary();
  const lanesQuery = useQueueLanes();
  const workersQuery = useWorkers();
  const throughputQuery = useQueueThroughput('60m');

  const [workerFilter, setWorkerFilter] = useState<'all' | WorkerState>('all');

  const queue = summaryQuery.data ?? null;
  const lanes = lanesQuery.data?.lanes ?? [];
  const workers = workersQuery.data?.items ?? [];
  const claimableLane = lanes.find((lane) => lane.id === 'claimable');
  const claimPulse = claimableLane?.claim_rate_pulse_60s ?? [];
  const claimRate = queue?.claim_rate_60s;

  const stateCounts = useMemo(() => {
    const counts: Record<WorkerState, number> = { active: 0, silent: 0, dead: 0, stopped: 0 };
    for (const worker of workers) counts[worker.state] += 1;
    return counts;
  }, [workers]);

  const visibleWorkers = useMemo(
    () => (workerFilter === 'all' ? workers : workers.filter((worker) => worker.state === workerFilter)),
    [workers, workerFilter],
  );

  const leaseWatch = useMemo<LeaseWatchItem[]>(() => {
    const map = new Map<string, LeaseWatchItem>();
    for (const lane of lanes) {
      if (lane.id !== 'running') continue;
      for (const sample of lane.samples) {
        map.set(sample.task_id, {
          task_id: sample.task_id,
          job_id: sample.job_id,
          worker_id: sample.worker_id ?? null,
          lease_remaining_s: sample.lease_remaining_s,
        });
      }
    }
    for (const worker of workers) {
      for (const task of worker.tasks) {
        if (map.has(task.task_id)) continue;
        map.set(task.task_id, {
          task_id: task.task_id,
          job_id: task.job_id,
          worker_id: task.worker_id ?? worker.worker_id,
          lease_remaining_s: task.lease_remaining_s,
        });
      }
    }
    return [...map.values()]
      .sort(
        (a, b) =>
          (a.lease_remaining_s ?? Number.POSITIVE_INFINITY) -
          (b.lease_remaining_s ?? Number.POSITIVE_INFINITY),
      )
      .slice(0, 10);
  }, [lanes, workers]);

  const throughputRows = useMemo(
    () =>
      [...(throughputQuery.data?.rows ?? [])].sort(
        (a, b) => b.completed + b.failed - (a.completed + a.failed),
      ),
    [throughputQuery.data?.rows],
  );

  const refreshing =
    summaryQuery.isFetching ||
    lanesQuery.isFetching ||
    workersQuery.isFetching ||
    throughputQuery.isFetching;

  const refreshAll = () => {
    void summaryQuery.refetch();
    void lanesQuery.refetch();
    void workersQuery.refetch();
    void throughputQuery.refetch();
  };

  const oldestColor =
    (queue?.oldest_pending_age_s ?? 0) > 900
      ? 'var(--danger)'
      : (queue?.oldest_pending_age_s ?? 0) > 300
        ? 'var(--warn)'
        : 'var(--text)';

  return (
    <div className="page">
      <header className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">FLOW · QUEUE &amp; WORKERS</div>
          <h1 className="page-title">{zh.pages.queue.title}</h1>
          <p className="page-desc">{zh.pages.queue.description}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <FreshnessBadge freshness={lanesQuery.data?.freshness ?? null} stale={summaryQuery.isError || lanesQuery.isError} />
          <Button
            variant="secondary"
            size="sm"
            loading={refreshing}
            leadingIcon={<RefreshCw size={12} strokeWidth={1.9} />}
            onClick={refreshAll}
          >
            {zh.common.refresh}
          </Button>
        </div>
      </header>

      {(summaryQuery.isError || lanesQuery.isError) && (
        <div
          role="alert"
          className="mb-4 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
        >
          队列遥测部分不可用：
          {summaryQuery.isError ? ` 摘要 ${describeError(summaryQuery.error)}。` : ''}
          {lanesQuery.isError ? ` 车道明细 ${describeError(lanesQuery.error)}。` : ''}
          已保留最近一次成功数据；未加载的计数保持为空。
        </div>
      )}

      <section aria-label="队列摘要" className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
        <QueueStat
          label={zh.lanes.claimable}
          value={formatInteger(queue?.claimable)}
          hint={zh.lanes.claimableHint}
          color="var(--ok)"
        />
        <QueueStat
          label={zh.lanes.backoff}
          value={formatInteger(queue?.backoff)}
          hint={zh.lanes.backoffHint}
          color="var(--warn)"
        />
        <QueueStat
          label={zh.lanes.running}
          value={formatInteger(queue?.running)}
          hint={zh.lanes.runningHint}
          color="var(--accent)"
        />
        <QueueStat
          label={zh.lanes.expired}
          value={formatInteger(queue?.expired_lease)}
          hint={zh.lanes.expiredHint}
          color="var(--sev-critical)"
        />
        <QueueStat
          label={zh.lanes.nullLease}
          value={formatInteger(queue?.null_lease)}
          hint={zh.lanes.nullLeaseHint}
          color="var(--sev-blocker)"
        />
        <QueueStat
          label={zh.lanes.oldestPending}
          value={formatDurationSec(queue?.oldest_pending_age_s)}
          hint={
            queue?.oldest_pending_created_at
              ? `created_at ${formatDateTime(queue.oldest_pending_created_at)}`
              : '无待处理任务'
          }
          color={oldestColor}
        />
      </section>

      <Card className="mt-4 min-w-0 overflow-hidden">
        <CardHeader
          eyebrow="FLOW · QUEUE LANES"
          title={
            <span className="inline-flex items-center gap-1.5">
              <Layers size={13} strokeWidth={1.9} aria-hidden="true" />
              队列五段
            </span>
          }
          description="五条横向任务带：可领取 / 退避中 / 执行中 / 租约过期 / 不可回收。展开样本可查看任务；点击样本打开 Job。"
          actions={
            <div className="flex items-center gap-2">
              <FreshnessBadge freshness={lanesQuery.data?.freshness ?? null} stale={lanesQuery.isError} />
              <span className="mono hidden text-[10px] text-faint sm:inline">
                {queue?.db_now ? `db_now ${formatDateTime(queue.db_now)}` : EMPTY}
              </span>
            </div>
          }
        />
        <CardContent className="pt-0">
          <QueueLanes
            summary={queue}
            lanes={lanesQuery.data?.lanes}
            onLaneClick={() => navigate('/jobs')}
            onSampleClick={(sample) => navigate(`/jobs/${encodeURIComponent(sample.job_id)}`)}
          />
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-2 text-[10px] text-faint">
            <span>{zh.queue.expiredNote}</span>
            <span>{zh.queue.nullLeaseNote}</span>
            <span className="mono ml-auto">
              {zh.lanes.claimRate}{' '}
              <span className="tnum text-muted">
                {typeof claimRate === 'number' ? `${claimRate.toFixed(1)}/s` : EMPTY}
              </span>
            </span>
          </div>
        </CardContent>
      </Card>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Card className="min-w-0">
          <CardHeader
            eyebrow="QUEUE · CLAIM PULSE"
            title={
              <span className="inline-flex items-center gap-1.5">
                <Activity size={13} strokeWidth={1.9} aria-hidden="true" />
                60s 领取速率脉冲
              </span>
            }
            description="服务端 60 秒领取速率；波形来自 /queue/lanes.claim_rate_pulse_60s。"
            actions={<Badge tone={claimRate && claimRate > 0 ? 'ok' : 'muted'} size="sm" dot>{claimRate && claimRate > 0 ? '领取中' : '无领取'}</Badge>}
          />
          <CardContent className="pt-0">
            <div className="flex items-end justify-between gap-3">
              <div>
                <div className="eyebrow">CLAIM / S</div>
                <div className="tnum mt-1 text-[28px] font-medium leading-none tracking-[-0.025em] text-ink">
                  {typeof claimRate === 'number' ? claimRate.toFixed(2) : EMPTY}
                </div>
              </div>
              <span className="mono text-[10px] text-faint">window 60s</span>
            </div>
            <div className="mt-3">
              {summaryQuery.isLoading && !queue ? (
                <Skeleton className="h-16 w-full" />
              ) : (
                <Sparkline
                  data={claimPulse}
                  height={64}
                  color="var(--ok)"
                  fill
                  showBaseline
                  ariaLabel={zh.lanes.claimRate}
                />
              )}
            </div>
            <p className="mt-2 border-t border-line pt-2 text-[10px] leading-relaxed text-faint">
              脉冲缺失时保留服务端速率数值；前端不采样、不补点。
            </p>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader
            eyebrow="LEASE · WATCH"
            title={
              <span className="inline-flex items-center gap-1.5">
                <Timer size={13} strokeWidth={1.9} aria-hidden="true" />
                租约倒计时
              </span>
            }
            description="运行中任务的 lease_remaining_s 快照；倒计时为 CSS 动画，不读取客户端时钟。"
            actions={<Badge tone="neutral" size="sm">{leaseWatch.length} 项</Badge>}
          />
          <CardContent className="pt-0">
            {lanesQuery.isLoading && !lanesQuery.data && workersQuery.isLoading && !workersQuery.data ? (
              <SkeletonRows rows={4} />
            ) : lanesQuery.isError && !lanesQuery.data && workersQuery.isError && !workersQuery.data ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] text-muted">
                租约明细不可用：{describeError(lanesQuery.error)}。Worker 心跳也不可用。
              </div>
            ) : leaseWatch.length === 0 ? (
              <EmptyState
                compact
                title="无运行中租约"
                description="执行中任务会在这里显示服务端租约剩余秒数。"
              />
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {leaseWatch.map((item) => (
                  <li key={item.task_id} className="border-b border-line last:border-b-0">
                    <button
                      type="button"
                      onClick={() => navigate(`/jobs/${encodeURIComponent(item.job_id)}`)}
                      title={`${item.task_id} · ${item.job_id}`}
                      className="flex w-full items-center gap-3 px-3 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
                    >
                      <span className="min-w-0 flex-1">
                        <span className="mono block truncate text-[10.5px] text-ink">{item.task_id}</span>
                        <span className="mono mt-0.5 flex items-center gap-2 truncate text-[10px] text-faint">
                          <span className="truncate">{item.job_id}</span>
                          {item.worker_id && <span className="truncate">{item.worker_id}</span>}
                        </span>
                      </span>
                      <LeaseCountdown seconds={item.lease_remaining_s} compact className="w-32 shrink-0" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <p className="mono mt-2 text-[9.5px] leading-relaxed text-faint">
              lease_remaining_s 为服务端快照 · &lt; 15s 红色 · &lt; 60s 琥珀色
            </p>
          </CardContent>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <Card className="min-w-0">
          <CardHeader
            eyebrow="WORKERS · FLEET"
            title={
              <span className="inline-flex items-center gap-1.5">
                <HeartPulse size={13} strokeWidth={1.9} aria-hidden="true" />
                Worker 舰队
              </span>
            }
            description="心跳年龄由服务端给出：active ≤ 90s · silent 90–600s · dead > 600s。stopped 为主动停止。"
            actions={<FreshnessBadge freshness={workersQuery.data?.freshness ?? null} stale={workersQuery.isError} />}
          />
          <CardContent className="pt-0">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-0.5 rounded-[4px] border border-line bg-panel2 p-0.5">
                {WORKER_FILTERS.map((option) => {
                  const active = workerFilter === option.value;
                  return (
                    <button
                      key={option.value}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setWorkerFilter(option.value)}
                      className={cn(
                        'inline-flex h-[22px] items-center gap-1 rounded-[2px] px-2 text-[10.5px] transition-colors duration-[140ms]',
                        active
                          ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
                          : 'text-faint hover:text-ink',
                      )}
                    >
                      {option.label}
                      <span className="tnum text-[9.5px] text-faint">
                        {option.value === 'all' ? workers.length : stateCounts[option.value]}
                      </span>
                    </button>
                  );
                })}
              </div>
              <span className="text-[10px] text-faint">{zh.workers.thresholdNote}</span>
            </div>

            <div className="mt-3">
              {workersQuery.isLoading && !workersQuery.data ? (
                <div className="grid gap-2 md:grid-cols-2">
                  {Array.from({ length: 4 }, (_, index) => (
                    <Skeleton key={index} className="h-40 w-full" />
                  ))}
                </div>
              ) : workersQuery.isError && !workersQuery.data ? (
                <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] text-muted">
                  Worker 注册表不可用：{describeError(workersQuery.error)}
                  <button
                    type="button"
                    onClick={() => void workersQuery.refetch()}
                    className="ml-2 text-accent-ink underline-offset-2 hover:underline"
                  >
                    {zh.common.retry}
                  </button>
                </div>
              ) : visibleWorkers.length === 0 ? (
                <EmptyState
                  compact
                  title={workerFilter === 'all' ? zh.workers.noWorkers : '该状态下无 Worker'}
                  description="状态阈值来自服务端心跳年龄；切换筛选查看其他状态。"
                />
              ) : (
                <div className="grid gap-2 md:grid-cols-2">
                  {visibleWorkers.map((worker) => (
                    <WorkerCard key={worker.worker_id} worker={worker} />
                  ))}
                </div>
              )}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-2 text-[10px] text-faint">
              {(['active', 'silent', 'dead', 'stopped'] as const).map((state) => (
                <span key={state} className="inline-flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="size-[5px] rounded-full"
                    style={{ backgroundColor: WORKER_STATE_COLOR[state] }}
                  />
                  {zh.status.worker[state]}
                  <span className="tnum text-muted">{formatInteger(stateCounts[state])}</span>
                </span>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader
            eyebrow="THROUGHPUT · ATTRIBUTED"
            title={
              <span className="inline-flex items-center gap-1.5">
                <Users size={13} strokeWidth={1.9} aria-hidden="true" />
                按 Worker 归属吞吐
              </span>
            }
            description="completed / failed 由服务端按 claim_id（认领归属）统计；Worker 更换后仍归属实际认领记录。"
            actions={<FreshnessBadge freshness={throughputQuery.data?.freshness ?? null} stale={throughputQuery.isError} />}
          />
          <CardContent className="pt-0">
            <div className="mb-2 flex items-center justify-between gap-2 text-[10px] text-faint">
              <span>
                窗口{' '}
                <span className="mono text-muted">
                  {throughputQuery.data ? formatDurationSec(throughputQuery.data.window_seconds) : '60m'}
                </span>
              </span>
              <span className="mono inline-flex items-center gap-1">
                <span className="rounded-[2px] border border-line bg-panel2 px-1 py-0.5 text-[9.5px] text-muted">claim_id</span>
                attribution
              </span>
            </div>

            {throughputQuery.isLoading && !throughputQuery.data ? (
              <SkeletonRows rows={5} />
            ) : throughputQuery.isError && !throughputQuery.data ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] text-muted">
                归属吞吐不可用：{describeError(throughputQuery.error)}
                <button
                  type="button"
                  onClick={() => void throughputQuery.refetch()}
                  className="ml-2 text-accent-ink underline-offset-2 hover:underline"
                >
                  {zh.common.retry}
                </button>
              </div>
            ) : throughputRows.length === 0 ? (
              <EmptyState
                compact
                title="窗口内无归属吞吐"
                description="没有已完成的认领记录，或吞吐读模型尚未刷新。"
              />
            ) : (
              <div className="overflow-x-auto rounded-[4px] border border-line">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th scope="col">Worker</th>
                      <th scope="col" className="text-right">完成</th>
                      <th scope="col" className="text-right">失败</th>
                      <th scope="col" className="text-right">成功率</th>
                      <th scope="col">脉冲</th>
                    </tr>
                  </thead>
                  <tbody>
                    {throughputRows.map((row) => {
                      const points = row.points?.map((point) => point.completed) ?? [];
                      return (
                        <tr key={row.worker_id}>
                          <td className="mono max-w-[180px] truncate text-[10.5px] text-ink" title={row.worker_id}>
                            {row.worker_id}
                          </td>
                          <td className="tnum text-right text-[11px] text-muted">{formatInteger(row.completed)}</td>
                          <td className="tnum text-right text-[11px]" style={{ color: row.failed > 0 ? 'var(--danger-ink)' : 'var(--text-faint)' }}>
                            {formatInteger(row.failed)}
                          </td>
                          <td className="tnum text-right text-[11px] text-muted">
                            {formatRatio(row.completed, row.completed + row.failed)}
                          </td>
                          <td className="w-24">
                            <Sparkline
                              data={points}
                              height={16}
                              color="var(--accent)"
                              fill={false}
                              ariaLabel={`${row.worker_id} 完成脉冲`}
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <p className="mt-2 border-t border-line pt-2 text-[10px] leading-relaxed text-faint">
              归属口径：claim_id 认领记录 → Worker。心跳异常不会回溯改写已完成任务的归属。
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
