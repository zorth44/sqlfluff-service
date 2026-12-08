import { lazy, Suspense, useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, ExternalLink, MonitorPlay } from 'lucide-react';
import {
  useAnalyticsTrends,
  useFailures,
  useIntegrity,
  useJobs,
  usePulseOverview,
  useQueueLanes,
} from '@/api/queries';
import type { AlertItem, InstanceStatus, JobStatus, TrendPoint } from '@/api/types';
import { Badge, jobStatusTone, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { Sparkline } from '@/components/charts/Sparkline';
import { QueueLanes } from '@/components/domain/QueueLanes';
import { ExplainPopover } from '@/components/overlays/ExplainPopover';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import {
  EMPTY,
  formatAgeSeconds,
  formatDurationSec,
  formatInteger,
} from '@/lib/format';
import { formatDateTime, formatDayLabel } from '@/lib/time';
import { alertColor, alertWeight, deriveQueueAlerts, mergeAlerts, type QueueAlert } from './queueAlerts';

/** Recharts stays out of the overview's first paint and only loads for the trend card. */
const TrendChart = lazy(async () => {
  const module = await import('@/components/charts/TrendChart');
  return { default: module.TrendChart };
});

/* ------------------------------------------------------------------ */
/* KPI strip                                                          */
/* ------------------------------------------------------------------ */

type DeltaTone = 'good' | 'bad' | 'neutral';

interface KpiTileProps {
  eyebrow: string;
  label: string;
  value: number | null;
  sub: string;
  tier: string;
  color: string;
  spark: number[];
  deltaPct: number | null;
  deltaTone: DeltaTone;
  definition: ReactNode;
  source: ReactNode;
  windowLabel: ReactNode;
  asOf: string | null;
  note?: ReactNode;
  loading: boolean;
}

function formatDelta(value: number | null): string | null {
  if (value === null || !Number.isFinite(value)) return null;
  const sign = value > 0 ? '+' : value < 0 ? '−' : '';
  return `${sign}${Math.abs(value).toFixed(1)}%`;
}

function trendDelta(points: TrendPoint[], key: 'jobs' | 'blocking'): number | null {
  if (points.length < 2) return null;
  const previous = points[points.length - 2][key];
  const last = points[points.length - 1][key];
  if (!Number.isFinite(previous) || previous <= 0) return null;
  return ((last - previous) / previous) * 100;
}

function KpiTile({
  eyebrow,
  label,
  value,
  sub,
  tier,
  color,
  spark,
  deltaPct,
  deltaTone,
  definition,
  source,
  windowLabel,
  asOf,
  note,
  loading,
}: KpiTileProps) {
  const delta = formatDelta(deltaPct);
  const deltaClass =
    deltaTone === 'good' ? 'text-ok-ink' : deltaTone === 'bad' ? 'text-danger-ink' : 'text-faint';

  return (
    <article className="panel relative flex min-w-0 flex-col overflow-hidden px-3.5 pb-2.5 pt-3">
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-px"
        style={{ backgroundColor: color, opacity: 0.75 }}
      />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="eyebrow truncate">{eyebrow}</div>
          <div className="mt-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            {loading ? (
              <Skeleton className="h-7 w-20" />
            ) : (
              <span className="tnum text-[28px] font-medium leading-none tracking-[-0.025em] text-ink">
                {value === null ? EMPTY : formatInteger(value)}
              </span>
            )}
            {delta && !loading && (
              <span className={cn('tnum text-[10px]', deltaClass)} title="较前一日汇总点">
                {delta}
              </span>
            )}
          </div>
          <div className="mt-1 truncate text-[10.5px] text-muted" title={label}>
            {label}
          </div>
        </div>
        <ExplainPopover
          definition={definition}
          source={source}
          window={windowLabel}
          asOf={asOf}
          note={note}
        />
      </div>

      <div className="mt-2 h-[22px]">
        {loading ? (
          <Skeleton className="h-[22px] w-full" />
        ) : (
          <Sparkline
            data={spark}
            height={22}
            color={color}
            fill={spark.length > 1}
            showBaseline
            ariaLabel={`${label} 趋势`}
          />
        )}
      </div>

      <div className="mt-1.5 flex items-center justify-between gap-2 border-t border-line pt-1.5 text-[10px] text-faint">
        <span className="tnum truncate" title={sub}>
          {sub}
        </span>
        <span className="mono shrink-0 tracking-[0.08em]">{tier}</span>
      </div>
    </article>
  );
}

/* ------------------------------------------------------------------ */
/* Alerts                                                             */
/* ------------------------------------------------------------------ */

function AlertRow({ alert, onOpen }: { alert: AlertItem; onOpen: () => void }) {
  const rule = (alert as QueueAlert).rule;
  return (
    <li className="border-b border-line last:border-b-0">
      <button
        type="button"
        onClick={onOpen}
        title={alert.detail ?? alert.title}
        className="flex w-full items-start gap-2.5 px-3 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
      >
        <span
          aria-hidden="true"
          className="mt-[5px] size-[6px] shrink-0 rounded-full"
          style={{ backgroundColor: alertColor(alert.severity) }}
        />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[11px] leading-snug text-ink">{alert.title}</span>
          {alert.detail && (
            <span className="mt-0.5 block truncate text-[10px] leading-snug text-faint">
              {alert.detail}
            </span>
          )}
        </span>
        {rule && <span className="mono shrink-0 pt-0.5 text-[9.5px] text-faint">{rule}</span>}
      </button>
    </li>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                               */
/* ------------------------------------------------------------------ */

const INSTANCE_COLOR: Record<InstanceStatus, string> = {
  healthy: 'var(--ok)',
  warning: 'var(--warn)',
  unhealthy: 'var(--danger)',
  unreachable: 'var(--text-faint)',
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

function failureLabel(code: string | null | undefined): string {
  return zh.failureClass[(code ?? 'UNKNOWN') as keyof typeof zh.failureClass] ?? zh.failureClass.UNKNOWN;
}

function jobStatusLabel(status: JobStatus): string {
  return zh.status.job[status] ?? status;
}

export default function OverviewPage() {
  const navigate = useNavigate();
  const overview = usePulseOverview();
  const lanesQuery = useQueueLanes();
  const [trendWindow, setTrendWindow] = useState<'7d' | '14d'>('7d');
  const trendsQuery = useAnalyticsTrends({ window: trendWindow });
  const integrityQuery = useIntegrity();
  const jobsQuery = useJobs({ page_size: 6, sort: 'created_at', order: 'desc' });
  const failuresQuery = useFailures({ page_size: 5 });

  const data = overview.data;
  const queue = data?.queue ?? null;
  const workers = data?.workers ?? null;
  const instances = data?.instances ?? [];

  const pulseTrends = data?.trends ?? [];
  const analyticsPoints = trendsQuery.data?.points ?? [];
  const sparkPoints = useMemo(
    () => (pulseTrends.length > 1 ? pulseTrends : analyticsPoints),
    [pulseTrends, analyticsPoints],
  );
  const chartPoints = analyticsPoints.length > 0 ? analyticsPoints : pulseTrends;
  const chartData = useMemo(
    () =>
      chartPoints.map((point) => ({
        day: point.day,
        jobs: point.jobs,
        violations: point.violations,
        blocking: point.blocking,
      })),
    [chartPoints],
  );

  const lastPoint = sparkPoints[sparkPoints.length - 1];
  const jobsDelta = trendDelta(sparkPoints, 'jobs');
  const blockingDelta = trendDelta(sparkPoints, 'blocking');

  const claimableLane = lanesQuery.data?.lanes.find((lane) => lane.id === 'claimable');
  const claimPulse = claimableLane?.claim_rate_pulse_60s ?? [];

  const checks = integrityQuery.data?.checks ?? [];
  const findings = checks.filter((check) => check.count > 0).length;
  const findingChecks = useMemo(
    () => checks.filter((check) => check.count > 0),
    [checks],
  );

  const derivedAlerts = useMemo(() => deriveQueueAlerts(queue, workers), [queue, workers]);
  const alerts = useMemo(
    () =>
      mergeAlerts(derivedAlerts, data?.alerts ?? []).sort(
        (a, b) => alertWeight(a.severity) - alertWeight(b.severity),
      ),
    [derivedAlerts, data?.alerts],
  );
  const worstAlert = useMemo(
    () =>
      alerts.reduce<AlertItem | null>(
        (worst, alert) =>
          !worst || alertWeight(alert.severity) < alertWeight(worst.severity) ? alert : worst,
        null,
      ),
    [alerts],
  );

  const blockingKpi = data?.kpis?.blocking;
  const jobs24h = lastPoint?.jobs ?? null;
  const blocking = blockingKpi?.value ?? lastPoint?.blocking ?? null;
  const jobsSpark = sparkPoints.length > 1 ? sparkPoints.map((point) => point.jobs) : [];
  const blockingSpark =
    sparkPoints.length > 1 ? sparkPoints.map((point) => point.blocking) : (blockingKpi?.spark ?? []);

  const asOf = data?.as_of ?? null;
  const checksAsOf = integrityQuery.data?.as_of ?? asOf;

  const openAlert = (alert: AlertItem) => {
    navigate(alert.href && alert.href.startsWith('/') ? alert.href : '/queue');
  };

  const openFailure = (jobId: string, failureClass: string | null) => {
    const query = new URLSearchParams();
    if (failureClass) query.set('failure_class', failureClass);
    query.set('job_id', jobId);
    navigate(`/failures?${query.toString()}`);
  };

  return (
    <div className="page">
      <header className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">PULSE · COMMAND OVERVIEW</div>
          <h1 className="page-title">你无法直接看见的队列</h1>
          <div className="mono mt-1 text-[9.5px] tracking-[0.18em] text-faint">
            THE QUEUE YOU CANNOT SEE
          </div>
          <p className="page-desc">
            队列压力、Worker 心跳、质量与完整性信号的实时指挥总览。所有年龄、时延与持续时间均由服务端计算，前端不做时间差。
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <FreshnessBadge freshness={data?.freshness ?? null} stale={overview.isError} />
          <Button
            variant="secondary"
            size="sm"
            leadingIcon={<MonitorPlay size={12} strokeWidth={1.9} />}
            onClick={() => navigate('/wall')}
          >
            进入大屏
          </Button>
        </div>
      </header>

      {overview.isError && !data && (
        <div
          role="alert"
          className="mb-4 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
        >
          遥测接口不可用：{overview.error?.message ?? '未知错误'}。KPI 与队列面板保持为空，不展示占位数据。
        </div>
      )}

      <section aria-label="关键指标" className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-5">
        <KpiTile
          eyebrow="JOBS · 24H"
          label="24h Jobs"
          value={jobs24h}
          sub={lastPoint ? `日汇总 ${formatDayLabel(lastPoint.day)}` : '等待日汇总'}
          tier="T2"
          color="var(--accent)"
          spark={jobsSpark}
          deltaPct={jobsDelta}
          deltaTone="neutral"
          definition="最近一个日汇总点的 Job 数量。日汇总按源库日期切分，因此与滚动 24 小时窗口可能存在边缘差异。"
          source="agg_daily_totals.jobs"
          windowLabel="最近 24h（日汇总）"
          asOf={asOf}
          note="变化百分比为最近两个日汇总点之间的计数变化，仅用于观察方向。"
          loading={overview.isLoading && !data}
        />
        <KpiTile
          eyebrow="QUEUE · CLAIMABLE"
          label="可领取队列"
          value={queue?.claimable ?? null}
          sub={`60s 领取速率 ${queue?.claim_rate_60s?.toFixed(1) ?? EMPTY}/s`}
          tier="T0"
          color="var(--ok)"
          spark={claimPulse}
          deltaPct={null}
          deltaTone="neutral"
          definition="满足领取条件、next_attempt_at 已到，正在等待 Worker 取走的 PENDING 任务数。"
          source="read_model_tasks · claimable"
          windowLabel="实时快照"
          asOf={lanesQuery.data?.as_of ?? asOf}
          note="KPI 数值为实时计数；迷你趋势使用 /queue/lanes 的 60s 领取速率波形（claim/s），不是计数序列。可领取 + 退避中 + 执行中 + 租约过期 + 不可回收 = 队列全景。"
          loading={overview.isLoading && !data}
        />
        <KpiTile
          eyebrow="WORKERS · ACTIVE"
          label="在线 Worker"
          value={workers?.active ?? null}
          sub={`活跃 ${formatInteger(workers?.active)} · 静默 ${formatInteger(workers?.silent)} · 失联 ${formatInteger(workers?.dead)}`}
          tier="T0"
          color="var(--accent)"
          spark={[]}
          deltaPct={null}
          deltaTone="neutral"
          definition="心跳年龄 ≤ 90s 的 Worker 数。90–600s 记为静默，>600s 记为失联；stopped 不参与在线计数。"
          source="read_model_workers · heartbeat_age_s"
          windowLabel="实时快照"
          asOf={asOf}
          note="Worker 状态由服务端心跳年龄判定，前端不做时钟差；该 KPI 无历史序列，迷你图仅显示基线。"
          loading={overview.isLoading && !data}
        />
        <KpiTile
          eyebrow="SEVERITY · BLOCKING"
          label="阻断 + 严重违规"
          value={blocking}
          sub={blockingKpi?.delta_pct !== undefined && blockingKpi?.delta_pct !== null
            ? `较上一窗口 ${blockingKpi.delta_pct > 0 ? '+' : ''}${blockingKpi.delta_pct.toFixed(1)}%`
            : 'BLOCKER + CRITICAL'}
          tier="T1+T2"
          color="var(--sev-critical)"
          spark={blockingSpark}
          deltaPct={blockingDelta}
          deltaTone={
            blockingDelta === null || blockingDelta === 0
              ? 'neutral'
              : blockingDelta > 0
                ? 'bad'
                : 'good'
          }
          definition="BLOCKER 与 CRITICAL 两个严重级别的违规之和（blocking = blocker + critical）。UNKNOWN 不计入阻断级。"
          source="read_model_jobs.severity · agg_daily_totals.blocking"
          windowLabel="实时 KPI · 趋势为日汇总"
          asOf={asOf}
          note={`规范顺序：${zh.severity.canonicalOrder}`}
          loading={overview.isLoading && !data}
        />
        <KpiTile
          eyebrow="INTEGRITY · FINDINGS"
          label="异常巡检项"
          value={integrityQuery.data ? findings : null}
          sub={
            integrityQuery.isError && !integrityQuery.data
              ? '巡检接口不可用'
              : integrityQuery.isLoading && !integrityQuery.data
                ? '载入完整性检查…'
                : `${formatInteger(checks.length)} 项检查 · ${formatInteger(findings)} 项发现`
          }
          tier="T3"
          color="var(--warn)"
          spark={[]}
          deltaPct={null}
          deltaTone="neutral"
          definition="最近一次完整性检查中 count > 0 的检查项数。检查覆盖卡滞展开、不可回收租约、收尾滞后、计数不一致等七项。"
          source="/integrity · checks[]"
          windowLabel="最近一次检查（5 分钟缓存）"
          asOf={checksAsOf}
          note="时钟 canary 单独展示在完整性页面，不计入巡检项；该 KPI 无历史序列，迷你图仅显示基线。"
          loading={integrityQuery.isLoading && !integrityQuery.data}
        />
      </section>

      <div className="mt-4">
        <Card className="min-w-0 overflow-hidden">
          <CardHeader
            eyebrow="FLOW · QUEUE LANES"
            title="实时队列五段"
            description="按领取语义拆分的横向任务带；点击样本可打开对应 Job。"
            actions={
              <Button
                variant="ghost"
                size="sm"
                trailingIcon={<ExternalLink size={11} strokeWidth={1.9} />}
                onClick={() => navigate('/queue')}
              >
                队列页
              </Button>
            }
          />
          <CardContent className="pt-0">
            <QueueLanes
              summary={queue}
              lanes={lanesQuery.data?.lanes}
              onLaneClick={() => navigate('/queue')}
              onSampleClick={(sample) => navigate(`/jobs/${encodeURIComponent(sample.job_id)}`)}
            />
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-2 text-[10px] text-faint">
              <span>
                {zh.lanes.oldestPending}{' '}
                <span className="tnum text-muted">{formatDurationSec(queue?.oldest_pending_age_s)}</span>
              </span>
              <span>
                {zh.lanes.claimRate}{' '}
                <span className="tnum text-muted">
                  {queue?.claim_rate_60s !== undefined ? `${queue.claim_rate_60s.toFixed(1)}/s` : EMPTY}
                </span>
              </span>
              <span className="mono ml-auto">
                db_now {queue?.db_now ? formatDateTime(queue.db_now) : EMPTY}
              </span>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="min-w-0">
          <CardHeader
            eyebrow="TRENDS · DAILY"
            title="质量与吞吐趋势"
            description="Job、违规与阻断级违规的日汇总序列；切换窗口只影响本卡片。"
            actions={
              <div className="flex items-center gap-2">
                <div className="inline-flex items-center gap-0.5 rounded-[4px] border border-line bg-panel2 p-0.5">
                  {(['7d', '14d'] as const).map((window) => (
                    <button
                      key={window}
                      type="button"
                      aria-pressed={trendWindow === window}
                      onClick={() => setTrendWindow(window)}
                      className={cn(
                        'h-[22px] rounded-[2px] px-2 text-[10.5px] transition-colors duration-[140ms]',
                        trendWindow === window
                          ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
                          : 'text-faint hover:text-ink',
                      )}
                    >
                      {window}
                    </button>
                  ))}
                </div>
                <FreshnessBadge freshness={trendsQuery.data?.freshness ?? null} stale={trendsQuery.isError} />
              </div>
            }
          />
          <CardContent className="pt-0">
            {trendsQuery.isLoading && !trendsQuery.data ? (
              <Skeleton className="h-[230px] w-full" />
            ) : trendsQuery.isError && chartData.length === 0 ? (
              <div className="flex h-[230px] flex-col items-center justify-center rounded-[4px] border border-line bg-panel2 px-4 text-center">
                <div className="text-[11.5px] text-muted">趋势数据不可用</div>
                <div className="mt-1 max-w-[48ch] text-[10px] leading-relaxed text-faint">
                  {trendsQuery.error?.message ?? '请稍后重试。'}
                </div>
                <Button
                  className="mt-3"
                  size="sm"
                  variant="secondary"
                  onClick={() => void trendsQuery.refetch()}
                >
                  {zh.common.retry}
                </Button>
              </div>
            ) : (
              <Suspense fallback={<Skeleton className="h-[230px] w-full" />}>
                <TrendChart
                  data={chartData}
                  series={[
                    { key: 'jobs', label: 'Job 数', color: 'var(--accent)' },
                    { key: 'violations', label: '违规数', color: 'var(--sev-major)' },
                    { key: 'blocking', label: '阻断 + 严重', color: 'var(--sev-critical)' },
                  ]}
                  height={230}
                  yFormatter={(value) => formatInteger(value)}
                />
              </Suspense>
            )}
          </CardContent>
        </Card>

        <Card className="flex min-h-0 min-w-0 flex-col">
          <CardHeader
            eyebrow="ALERTS · ACTIVE"
            title={
              <span className="inline-flex items-center gap-1.5">
                <AlertTriangle size={13} strokeWidth={1.9} className="text-warn-ink" aria-hidden="true" />
                活动队列告警
              </span>
            }
            description="客户端按服务端阈值镜像判定，与服务端 alerts 合并去重。"
            actions={
              <Badge
                tone={
                  overview.isError && !data
                    ? 'warn'
                    : alerts.length > 0
                      ? worstAlert?.severity === 'BLOCKER' || worstAlert?.severity === 'CRITICAL'
                        ? 'danger'
                        : 'warn'
                      : 'ok'
                }
                size="sm"
                dot
              >
                {overview.isError && !data
                  ? '未知'
                  : alerts.length > 0
                    ? `${alerts.length} 条`
                    : '正常'}
              </Badge>
            }
          />
          <CardContent className="flex min-h-0 flex-1 flex-col pt-0">
            {overview.isLoading && !data ? (
              <SkeletonRows rows={3} />
            ) : overview.isError && !data ? (
              <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2.5 text-[11px] leading-relaxed text-warn-ink">
                无法判定活动告警：/pulse/overview 当前不可用。未加载的数据不会被当作“正常”。
              </div>
            ) : alerts.length === 0 ? (
              <div className="flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft px-3 py-2.5">
                <CheckCircle2 size={14} strokeWidth={1.9} className="mt-px shrink-0 text-ok-ink" aria-hidden="true" />
                <div>
                  <div className="text-[11.5px] font-medium text-ok-ink">队列阈值全部正常</div>
                  <div className="mt-0.5 text-[10px] leading-relaxed text-muted">
                    待处理、最老任务、Worker 心跳与租约均未触达告警边界。
                  </div>
                </div>
              </div>
            ) : (
              <ul className="min-h-0 flex-1 overflow-y-auto rounded-[4px] border border-line">
                {alerts.map((alert) => (
                  <AlertRow key={alert.id} alert={alert} onOpen={() => openAlert(alert)} />
                ))}
              </ul>
            )}
            <p className="mono mt-2 text-[9.5px] leading-relaxed text-faint">
              pending_total &gt; 500 · oldest_pending_age_s &gt; 300 · active_workers = 0 · expired/null lease &gt; 0
            </p>
          </CardContent>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)]">
        <Card className="min-w-0">
          <CardHeader
            eyebrow="JOBS · RECENT"
            title="最近 Job"
            description="按创建时间倒序；点击打开 Job 检查器。"
            actions={
              <div className="flex items-center gap-2">
                <FreshnessBadge freshness={jobsQuery.data?.freshness ?? null} stale={jobsQuery.isError} />
                <Button
                  variant="ghost"
                  size="sm"
                  trailingIcon={<ExternalLink size={11} strokeWidth={1.9} />}
                  onClick={() => navigate('/jobs')}
                >
                  任务浏览
                </Button>
              </div>
            }
          />
          <CardContent className="pt-0">
            {jobsQuery.isLoading && !jobsQuery.data ? (
              <SkeletonRows rows={5} />
            ) : jobsQuery.isError && !jobsQuery.data ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[11px] text-muted">
                无法读取最近 Job。
                <button
                  type="button"
                  onClick={() => void jobsQuery.refetch()}
                  className="ml-2 text-accent-ink underline-offset-2 hover:underline"
                >
                  重试
                </button>
              </div>
            ) : (jobsQuery.data?.items.length ?? 0) === 0 ? (
              <EmptyState compact title="窗口内无 Job" description="当前时间窗口没有可展示的任务。" />
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {jobsQuery.data?.items.map((job) => (
                  <li key={job.job_id} className="border-b border-line last:border-b-0">
                    <button
                      type="button"
                      onClick={() => navigate(`/jobs/${encodeURIComponent(job.job_id)}`)}
                      title={job.job_id}
                      className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
                    >
                      <Badge tone={jobStatusTone(job.status)} size="sm" title={job.status}>
                        {jobStatusLabel(job.status)}
                      </Badge>
                      <span className="min-w-0 flex-1">
                        <span className="mono block truncate text-[10.5px] text-ink">{job.job_id}</span>
                        <span className="mt-0.5 flex items-center gap-1.5 text-[10px] text-faint">
                          <span className="truncate">{job.product_name || '—'}</span>
                          <span className="mono truncate">{job.user_id}</span>
                          {job.boc_batch_number && (
                            <span className="mono truncate text-faint">BOC {job.boc_batch_number}</span>
                          )}
                        </span>
                      </span>
                      <span className="shrink-0 text-right">
                        <span className="tnum block text-[10.5px] text-muted">
                          {formatInteger(job.tasks.success)}/{formatInteger(job.tasks.total)}
                        </span>
                        <span className="tnum mt-0.5 block text-[10px] text-faint">
                          {formatAgeSeconds(job.created_age_s)}
                        </span>
                      </span>
                      <span
                        className="tnum w-10 shrink-0 text-right text-[11px]"
                        title="阻断级违规（BLOCKER + CRITICAL）"
                        style={{
                          color: job.severity.blocking > 0 ? 'var(--sev-critical-ink)' : 'var(--text-faint)',
                        }}
                      >
                        {formatInteger(job.severity.blocking)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader
            eyebrow="FAILURES · RECENT"
            title="最近失败"
            description="点击跳转失败分诊，并带上失败类别筛选。"
            actions={
              <div className="flex items-center gap-2">
                <FreshnessBadge freshness={failuresQuery.data?.freshness ?? null} stale={failuresQuery.isError} />
                <Button
                  variant="ghost"
                  size="sm"
                  trailingIcon={<ExternalLink size={11} strokeWidth={1.9} />}
                  onClick={() => navigate('/failures')}
                >
                  失败分诊
                </Button>
              </div>
            }
          />
          <CardContent className="pt-0">
            {failuresQuery.isLoading && !failuresQuery.data ? (
              <SkeletonRows rows={4} />
            ) : failuresQuery.isError && !failuresQuery.data ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[11px] text-muted">
                无法读取最近失败。
                <button
                  type="button"
                  onClick={() => void failuresQuery.refetch()}
                  className="ml-2 text-accent-ink underline-offset-2 hover:underline"
                >
                  重试
                </button>
              </div>
            ) : (failuresQuery.data?.items.length ?? 0) === 0 ? (
              <EmptyState compact title="窗口内无失败" description="当前窗口没有失败任务。" />
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {failuresQuery.data?.items.map((failure) => {
                  const code = failure.failure_class ?? 'UNKNOWN';
                  return (
                    <li key={failure.task_id} className="border-b border-line last:border-b-0">
                      <button
                        type="button"
                        onClick={() => openFailure(failure.job_id, failure.failure_class)}
                        title={failure.last_error ?? failure.error_message ?? failure.task_id}
                        className="flex w-full items-center gap-2.5 px-3 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]"
                      >
                        <Badge tone={FAILURE_TONE[code] ?? 'neutral'} size="sm" dot>
                          {failureLabel(code)}
                        </Badge>
                        <span className="min-w-0 flex-1">
                          <span className="mono block truncate text-[10.5px] text-ink">
                            {failure.task_id}
                          </span>
                          <span className="mt-0.5 block truncate text-[10px] text-faint">
                            {failure.product_name || '—'} · {failure.user_id}
                          </span>
                        </span>
                        {failure.retryable && (
                          <Badge tone="accent" size="sm">
                            {zh.failures.retryable}
                          </Badge>
                        )}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            <p className="mt-2 text-[10px] leading-relaxed text-faint">
              跳过无效 SQL（SKIPPED_INVALID_SQL）不属于真实失败，不计入失败率。
            </p>
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader
            eyebrow="TRUST · INSTANCES"
            title="实例健康"
            description="上游深健康检查的最新快照。"
            actions={
              <Button
                variant="ghost"
                size="sm"
                trailingIcon={<ExternalLink size={11} strokeWidth={1.9} />}
                onClick={() => navigate('/instances')}
              >
                详情
              </Button>
            }
          />
          <CardContent className="pt-0">
            {overview.isLoading && !data ? (
              <SkeletonRows rows={3} />
            ) : overview.isError && !data ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[11px] text-muted">
                遥测接口不可用，无法读取实例脉冲。
              </div>
            ) : instances.length === 0 ? (
              <EmptyState compact title="未配置实例" description="在实例健康页添加上游目标后，这里会显示实时状态。" />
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
                              : { backgroundColor: color, boxShadow: `0 0 0 2px color-mix(in srgb, ${color} 16%, transparent)` }
                          }
                        />
                        <span className="min-w-0 flex-1 truncate text-[11px] text-ink">{instance.name}</span>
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
            <div className="mt-2 flex items-center justify-between text-[10px] text-faint">
              <span>{instances.length} 个目标</span>
              <span className="mono">{data?.as_of ? `as_of ${formatDateTime(data.as_of)}` : EMPTY}</span>
            </div>
          </CardContent>
        </Card>
      </div>

      {findingChecks.length > 0 && (
        <p className="mt-3 text-[10px] text-faint">
          完整性发现：{' '}
          {findingChecks.map((check) => (
            <span key={check.id} className="mono mr-2 text-warn-ink">
              {check.id} · {check.count}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
