import { useMemo, useState } from 'react';
import { z } from 'zod';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Download,
  Minus,
  Search,
} from 'lucide-react';
import type {
  AnalyticsWindow,
  ScorecardDim,
  SlaGroup,
  TrendPoint,
} from '@/api/types';
import {
  downloadAnalyticsCsv,
  saveDownload,
  useAnalyticsRules,
  useAnalyticsTrends,
  useScorecards,
  useSla,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useUrlFilters } from '@/lib/urlState';
import { useDebouncedValue } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDurationMs, formatInteger, formatRate, formatSigned } from '@/lib/format';
import { formatDayLabel } from '@/lib/time';
import { severityLabel } from '@/lib/severity';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import { useToast } from '@/components/ui/Toast';
import { FilterBar } from '@/components/data/FilterBar';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { TrendChart } from '@/components/charts/TrendChart';

const copy = {
  eyebrow: 'QUALITY · T2 聚合',
  exportCsv: '导出 CSV',
  exportStarted: '导出已开始',
  exportFailed: '导出失败',
  exportDescription: '聚合数据已按当前窗口与筛选条件生成。',
  window: '时间窗口',
  product: '产品',
  productPlaceholder: '产品名称（精确）',
  dialect: '方言',
  allDialects: '全部方言',
  reset: '重置筛选',
  trendTitle: '质量趋势',
  trendDescription: '每日作业、违规与阻断级命中；右侧为干净文件率。',
  jobs: '作业数',
  violations: '违规总数',
  blocking: '阻断级',
  cleanRate: '干净文件率',
  tasks: '任务数',
  unmapped: '未映射',
  heroCounts: '作业 / 违规 / 阻断',
  heroRate: '干净文件率',
  scorecards: '质量评分卡',
  sla: 'SLA 耗时分析',
  rules: '规则违规热点榜',
  scorecardsTitle: '质量评分卡',
  scorecardsDescription: '按产品、用户或方言聚合；趋势为违规数相较上一同长度窗口的变化。',
  dimProduct: '产品',
  dimUser: '用户',
  dimDialect: '方言',
  sortBy: '排序',
  sortViolations: '按违规数',
  sortBlocking: '按阻断数',
  sortCleanRate: '按干净率',
  sortJobs: '按作业数',
  scoreValue: '维度值',
  scoreClean: '干净率',
  scoreFailure: '失败率',
  scoreTrend: '违规趋势',
  slaTitle: 'SLA 耗时分析',
  slaDescription: '成功任务的队列等待与处理耗时分位数；所有数值由服务端计算。',
  groupBy: '分组',
  groupOverall: '整体',
  groupDialect: '方言',
  groupProduct: '产品',
  groupDay: '按天',
  group: '分组',
  nTasks: '任务数',
  queueP50: '队列 P50',
  queueP95: '队列 P95',
  procP50: '处理 P50',
  procP95: '处理 P95',
  over30m: '超过 30 分钟（服务未强制超时）',
  over30mShort: '超过 30 分钟',
  over30mHint: '仅统计成功任务的进程耗时；服务未对单任务强制超时。',
  slaNote: '处理耗时 = updated_at − started_at（服务端计算）。',
  rulesTitle: '规则违规热点榜',
  rulesDescription: '按窗口内命中数排序；申诉命中与未映射命中单独列出。',
  rank: '排名',
  ruleCode: '规则代码',
  ruleName: '规则名称',
  severity: '严重级别',
  hits: '命中',
  files: '影响文件',
  appealed: '申诉命中',
  unmappedHits: '未映射命中',
  noScorecards: '窗口内无评分卡数据',
  noSla: '窗口内无 SLA 数据',
  noRules: '窗口内无规则命中',
  noTrend: '窗口内无趋势数据',
  retry: '重试',
  loadFailed: '数据加载失败',
  note: '评分卡与热点榜来自 T2 日聚合，可能滞后最多 5 分钟。',
};

const analyticsSchema = z.object({
  window: z.enum(['7d', '14d', '30d', '90d']).default('7d'),
  product: z.string().default(''),
  dialect: z.string().default(''),
  tab: z.enum(['scorecards', 'sla', 'rules']).default('scorecards'),
});

const WINDOWS: AnalyticsWindow[] = ['7d', '14d', '30d', '90d'];
const WINDOW_LABELS: Record<AnalyticsWindow, string> = {
  '7d': '7d',
  '14d': '14d',
  '30d': '30d',
  '90d': '90d',
};

const SCORE_DIMS: Array<{ id: ScorecardDim; label: string }> = [
  { id: 'product', label: copy.dimProduct },
  { id: 'user', label: copy.dimUser },
  { id: 'dialect', label: copy.dimDialect },
];

const SCORE_SORTS: Array<{
  id: 'violations' | 'blocking' | 'clean_rate' | 'jobs';
  label: string;
}> = [
  { id: 'violations', label: copy.sortViolations },
  { id: 'blocking', label: copy.sortBlocking },
  { id: 'clean_rate', label: copy.sortCleanRate },
  { id: 'jobs', label: copy.sortJobs },
];

const SLA_GROUPS: Array<{ id: SlaGroup; label: string }> = [
  { id: 'overall', label: copy.groupOverall },
  { id: 'dialect', label: copy.groupDialect },
  { id: 'product', label: copy.groupProduct },
  { id: 'day', label: copy.groupDay },
];

const DIALECT_OPTIONS = [
  { value: '', label: copy.allDialects },
  { value: 'ansi', label: 'ansi' },
  { value: 'hive', label: 'hive' },
  { value: 'gbase8a', label: 'gbase8a' },
];

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function SegmentButton({
  active,
  onClick,
  children,
  title,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={title}
      aria-pressed={active}
      className={cn(
        'h-[24px] rounded-[3px] px-2 text-[11px] transition-colors duration-[140ms]',
        active
          ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
          : 'text-faint hover:text-ink',
      )}
    >
      {children}
    </button>
  );
}

function MetricTile({
  label,
  value,
  hint,
  tone = 'default',
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: 'default' | 'warn' | 'danger' | 'ok';
}) {
  return (
    <div className="panel-inset min-w-0 px-3 py-2.5">
      <div className="eyebrow truncate">{label}</div>
      <div
        className={cn(
          'tnum mt-1.5 text-[20px] font-medium leading-none tracking-[-0.02em]',
          tone === 'danger'
            ? 'text-danger-ink'
            : tone === 'warn'
              ? 'text-warn-ink'
              : tone === 'ok'
                ? 'text-ok-ink'
                : 'text-ink',
        )}
      >
        {value}
      </div>
      {hint && <div className="mt-1 truncate text-[10px] text-faint">{hint}</div>}
    </div>
  );
}

function SectionError({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry: () => void;
}) {
  return (
    <EmptyState
      icon={<AlertTriangle size={15} strokeWidth={1.7} />}
      title={copy.loadFailed}
      description={errorText(error)}
      action={
        <Button variant="secondary" size="sm" onClick={onRetry}>
          {copy.retry}
        </Button>
      }
    />
  );
}

function TrendCell({ value }: { value: number | null }) {
  if (value === null || !Number.isFinite(value)) {
    return <span className="text-faint">—</span>;
  }
  if (value === 0) {
    return (
      <span className="tnum inline-flex items-center gap-1 text-muted">
        <Minus size={10} strokeWidth={2} />
        0%
      </span>
    );
  }
  const positive = value > 0;
  return (
    <span
      className={cn(
        'tnum inline-flex items-center gap-0.5 whitespace-nowrap',
        positive ? 'text-danger-ink' : 'text-ok-ink',
      )}
      title="与上一同长度窗口相比的违规变化"
    >
      {positive ? <ArrowUpRight size={11} strokeWidth={2} /> : <ArrowDownRight size={11} strokeWidth={2} />}
      {formatSigned(value, (item) => `${item.toFixed(1)}%`)}
    </span>
  );
}

function groupLabel(group: string): string {
  if (group === 'all' || group === 'overall') return copy.groupOverall;
  if (/^\d{4}-\d{2}-\d{2}$/.test(group)) return formatDayLabel(group);
  return group || '—';
}

export default function AnalyticsPage() {
  const { value: filters, setValue: setFilters } = useUrlFilters(analyticsSchema);
  const { toast } = useToast();
  const [dim, setDim] = useState<ScorecardDim>('product');
  const [scoreSort, setScoreSort] = useState<'violations' | 'blocking' | 'clean_rate' | 'jobs'>(
    'violations',
  );
  const [slaGroup, setSlaGroup] = useState<SlaGroup>('overall');
  const [exporting, setExporting] = useState(false);

  const window = filters.window;
  const product = filters.product.trim();
  const debouncedProduct = useDebouncedValue(product, 300);
  const dialect = filters.dialect;
  const filterDirty =
    filters.window !== '7d' || filters.product !== '' || filters.dialect !== '';

  const trends = useAnalyticsTrends({
    window,
    product: debouncedProduct || undefined,
    dialect: dialect || undefined,
  });
  const scorecards = useScorecards({
    dim,
    window,
    limit: 100,
    sort: scoreSort,
  });
  const sla = useSla({ window, group_by: slaGroup });
  const rules = useAnalyticsRules({
    window,
    product: debouncedProduct || undefined,
    dialect: dialect || undefined,
    limit: 100,
  });

  const latest: TrendPoint | null = useMemo(() => {
    const points = trends.data?.points ?? [];
    return points.length > 0 ? points[points.length - 1] : null;
  }, [trends.data]);

  const chartData = useMemo(
    () =>
      (trends.data?.points ?? []).map((point) => ({
        day: point.day,
        jobs: point.jobs,
        violations: point.violations,
        blocking: point.blocking,
        clean_rate_pct:
          typeof point.clean_rate === 'number'
            ? Number((point.clean_rate * 100).toFixed(2))
            : null,
      })),
    [trends.data],
  );

  const totalOver30 = useMemo(
    () => (sla.data?.rows ?? []).reduce((sum, row) => sum + row.over_30m, 0),
    [sla.data],
  );

  const maxHits = useMemo(
    () => (rules.data?.rows ?? []).reduce((max, row) => Math.max(max, row.hits), 0),
    [rules.data],
  );

  const handleExport = async () => {
    setExporting(true);
    try {
      const result = await downloadAnalyticsCsv({
        window,
        product: product || undefined,
        dialect: dialect || undefined,
      });
      saveDownload(result, `analytics-${window}.csv`);
      toast({
        title: copy.exportStarted,
        description: result.masked ? '当前角色导出内容已按服务端策略遮蔽。' : copy.exportDescription,
        variant: result.masked ? 'warning' : 'success',
      });
    } catch (error) {
      toast({ title: copy.exportFailed, description: errorText(error), variant: 'error' });
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.analytics.title}</h1>
          <p className="page-desc">{zh.pages.analytics.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <FreshnessBadge freshness={trends.data?.freshness} tier="T2" />
          <Button
            variant="secondary"
            size="md"
            loading={exporting}
            leadingIcon={<Download size={13} strokeWidth={1.9} />}
            onClick={() => void handleExport()}
          >
            {copy.exportCsv}
          </Button>
        </div>
      </div>

      <FilterBar>
        <div
          className="inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5"
          role="group"
          aria-label={copy.window}
        >
          {WINDOWS.map((item) => (
            <SegmentButton
              key={item}
              active={window === item}
              title={item}
              onClick={() => setFilters({ window: item })}
            >
              {WINDOW_LABELS[item]}
            </SegmentButton>
          ))}
        </div>

        <Input
          value={filters.product}
          onChange={(event) => setFilters({ product: event.target.value })}
          placeholder={copy.productPlaceholder}
          aria-label={copy.product}
          leading={<Search size={12} strokeWidth={1.8} />}
          containerClassName="w-[190px]"
        />

        <Select
          value={dialect}
          onChange={(event) => setFilters({ dialect: event.target.value })}
          options={DIALECT_OPTIONS}
          aria-label={copy.dialect}
          containerClassName="w-[148px]"
          mono
        />

        {filterDirty && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setFilters({ window: '7d', product: '', dialect: '' })}
          >
            {copy.reset}
          </Button>
        )}
      </FilterBar>

      <div className="mt-4 space-y-4">
        <Card className="overflow-hidden">
          <CardHeader
            eyebrow="T2 · 每日汇总"
            title={copy.trendTitle}
            description={copy.trendDescription}
            actions={<FreshnessBadge freshness={trends.data?.freshness} tier="T2" />}
          />
          <CardContent>
            {trends.isPending ? (
              <div className="space-y-3">
                <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                  {Array.from({ length: 4 }, (_, index) => (
                    <Skeleton key={index} className="h-[66px] w-full" />
                  ))}
                </div>
                <Skeleton className="h-[240px] w-full" />
              </div>
            ) : trends.isError ? (
              <SectionError error={trends.error} onRetry={() => void trends.refetch()} />
            ) : latest ? (
              <>
                <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                  <MetricTile
                    label={copy.jobs}
                    value={formatInteger(latest.jobs)}
                    hint={`${formatDayLabel(latest.day)} · ${copy.tasks} ${formatInteger(latest.tasks)}`}
                  />
                  <MetricTile
                    label={copy.violations}
                    value={formatInteger(latest.violations)}
                    hint={`${copy.unmapped} ${formatInteger(latest.unmapped)}`}
                    tone={latest.violations > 0 ? 'warn' : 'ok'}
                  />
                  <MetricTile
                    label={copy.blocking}
                    value={formatInteger(latest.blocking)}
                    hint="BLOCKER + CRITICAL"
                    tone={latest.blocking > 0 ? 'danger' : 'ok'}
                  />
                  <MetricTile
                    label={copy.cleanRate}
                    value={formatRate(latest.clean_rate)}
                    hint="SUCCESS 且违规为 0 的文件"
                    tone="ok"
                  />
                </div>

                <div className="mt-4 grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                  <div className="min-w-0">
                    <div className="eyebrow mb-2">{copy.heroCounts}</div>
                    <TrendChart
                      data={chartData}
                      series={[
                        { key: 'jobs', label: copy.jobs },
                        { key: 'violations', label: copy.violations, color: 'var(--warn)' },
                        { key: 'blocking', label: copy.blocking, color: 'var(--danger)' },
                      ]}
                      height={218}
                      yFormatter={(value) => formatInteger(value)}
                    />
                  </div>
                  <div className="min-w-0">
                    <div className="eyebrow mb-2">{copy.heroRate}</div>
                    <TrendChart
                      data={chartData}
                      series={[
                        {
                          key: 'clean_rate_pct',
                          label: `${copy.cleanRate} %`,
                          color: 'var(--ok)',
                        },
                      ]}
                      height={218}
                      yFormatter={(value) => `${value.toFixed(0)}%`}
                    />
                  </div>
                </div>
              </>
            ) : (
              <EmptyState compact title={copy.noTrend} description="请扩大时间窗口或清除产品/方言筛选。" />
            )}
          </CardContent>
        </Card>

        <Tabs
          value={filters.tab}
          onValueChange={(value) => setFilters({ tab: value as typeof filters.tab })}
        >
          <TabsList className="px-1">
            <TabsTrigger value="scorecards">{copy.scorecards}</TabsTrigger>
            <TabsTrigger value="sla">{copy.sla}</TabsTrigger>
            <TabsTrigger value="rules">{copy.rules}</TabsTrigger>
          </TabsList>

          <TabsContent value="scorecards" className="mt-4">
            <Card className="overflow-hidden">
              <CardHeader
                eyebrow="SCORECARDS"
                title={copy.scorecardsTitle}
                description={copy.scorecardsDescription}
                actions={
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      className="inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5"
                      role="group"
                      aria-label="评分维度"
                    >
                      {SCORE_DIMS.map((item) => (
                        <SegmentButton
                          key={item.id}
                          active={dim === item.id}
                          onClick={() => setDim(item.id)}
                        >
                          {item.label}
                        </SegmentButton>
                      ))}
                    </div>
                    <Select
                      value={scoreSort}
                      onChange={(event) =>
                        setScoreSort(event.target.value as typeof scoreSort)
                      }
                      options={SCORE_SORTS.map((item) => ({ value: item.id, label: item.label }))}
                      aria-label={copy.sortBy}
                      containerClassName="w-[118px]"
                    />
                    <FreshnessBadge freshness={scorecards.data?.freshness} tier="T2" />
                  </div>
                }
              />
              <div className="overflow-x-auto">
                {scorecards.isPending ? (
                  <div className="px-4 pb-4">
                    <SkeletonRows rows={6} />
                  </div>
                ) : scorecards.isError ? (
                  <SectionError error={scorecards.error} onRetry={() => void scorecards.refetch()} />
                ) : (scorecards.data?.rows.length ?? 0) === 0 ? (
                  <EmptyState compact title={copy.noScorecards} description="当前窗口与筛选条件下没有聚合记录。" />
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>{copy.scoreValue}</th>
                        <th className="text-right">{copy.jobs}</th>
                        <th className="text-right">{copy.tasks}</th>
                        <th className="text-right">{copy.violations}</th>
                        <th className="text-right">{copy.blocking}</th>
                        <th className="text-right">{copy.scoreClean}</th>
                        <th className="text-right">{copy.scoreFailure}</th>
                        <th className="text-right">{copy.scoreTrend}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scorecards.data?.rows.map((row) => (
                        <tr key={row.value}>
                          <td>
                            <span
                              className={cn(
                                'block max-w-[260px] truncate text-[12px] text-ink',
                                dim !== 'product' && 'mono text-[11px]',
                              )}
                              title={row.value}
                            >
                              {row.value || '—'}
                            </span>
                          </td>
                          <td className="tnum text-right text-ink">{formatInteger(row.jobs)}</td>
                          <td className="tnum text-right">{formatInteger(row.tasks)}</td>
                          <td className="tnum text-right text-ink">{formatInteger(row.violations)}</td>
                          <td className="tnum text-right">
                            {row.blocking > 0 ? (
                              <span className="text-danger-ink">{formatInteger(row.blocking)}</span>
                            ) : (
                              formatInteger(row.blocking)
                            )}
                          </td>
                          <td className="tnum text-right text-ok-ink">{formatRate(row.clean_rate)}</td>
                          <td className="tnum text-right">{formatRate(row.failure_rate)}</td>
                          <td className="text-right">
                            <TrendCell value={row.trend_pct} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              <div className="border-t border-line px-4 py-2 text-[10px] text-faint">{copy.note}</div>
            </Card>
          </TabsContent>

          <TabsContent value="sla" className="mt-4">
            <Card className="overflow-hidden">
              <CardHeader
                eyebrow="SLA"
                title={copy.slaTitle}
                description={copy.slaDescription}
                actions={
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      className="inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5"
                      role="group"
                      aria-label={copy.groupBy}
                    >
                      {SLA_GROUPS.map((item) => (
                        <SegmentButton
                          key={item.id}
                          active={slaGroup === item.id}
                          onClick={() => setSlaGroup(item.id)}
                        >
                          {item.label}
                        </SegmentButton>
                      ))}
                    </div>
                    <FreshnessBadge freshness={sla.data?.freshness} tier="T2" />
                  </div>
                }
              />
              <div className="px-4 pb-3">
                <div
                  className={cn(
                    'panel-inset flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2',
                    totalOver30 > 0
                      ? 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)]'
                      : '',
                  )}
                >
                  <span className="text-[11px] text-muted">{copy.over30m}</span>
                  <span
                    className={cn(
                      'tnum text-[16px] font-medium leading-none',
                      totalOver30 > 0 ? 'text-warn-ink' : 'text-ink',
                    )}
                  >
                    {formatInteger(totalOver30)}
                  </span>
                  <span className="text-[10px] text-faint">{copy.over30mHint}</span>
                </div>
              </div>
              <div className="overflow-x-auto">
                {sla.isPending ? (
                  <div className="px-4 pb-4">
                    <SkeletonRows rows={5} />
                  </div>
                ) : sla.isError ? (
                  <SectionError error={sla.error} onRetry={() => void sla.refetch()} />
                ) : (sla.data?.rows.length ?? 0) === 0 ? (
                  <EmptyState compact title={copy.noSla} description="当前窗口内没有可计算的成功任务样本。" />
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>{copy.group}</th>
                        <th className="text-right">{copy.nTasks}</th>
                        <th className="text-right">{copy.queueP50}</th>
                        <th className="text-right">{copy.queueP95}</th>
                        <th className="text-right">{copy.procP50}</th>
                        <th className="text-right">{copy.procP95}</th>
                        <th className="text-right">{copy.over30m}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sla.data?.rows.map((row) => (
                        <tr key={row.group}>
                          <td>
                            <span className={cn('text-[12px] text-ink', /^\d{4}-\d{2}-\d{2}$/.test(row.group) && 'mono tnum')}>
                              {groupLabel(row.group)}
                            </span>
                          </td>
                          <td className="tnum text-right">{formatInteger(row.n_tasks)}</td>
                          <td className="tnum text-right text-ink">
                            {formatDurationMs(row.queue_p50_ms)}
                          </td>
                          <td className="tnum text-right">
                            {formatDurationMs(row.queue_p95_ms)}
                          </td>
                          <td className="tnum text-right text-ink">
                            {formatDurationMs(row.proc_p50_ms)}
                          </td>
                          <td className="tnum text-right">{formatDurationMs(row.proc_p95_ms)}</td>
                          <td className="text-right">
                            {row.over_30m > 0 ? (
                              <Badge tone="warn" size="sm" dot>
                                {formatInteger(row.over_30m)}
                              </Badge>
                            ) : (
                              <span className="tnum text-muted">0</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              <div className="border-t border-line px-4 py-2 text-[10px] text-faint">{copy.slaNote}</div>
            </Card>
          </TabsContent>

          <TabsContent value="rules" className="mt-4">
            <Card className="overflow-hidden">
              <CardHeader
                eyebrow="HOTSPOTS"
                title={copy.rulesTitle}
                description={copy.rulesDescription}
                actions={<FreshnessBadge freshness={rules.data?.freshness} tier="T2" />}
              />
              <div className="overflow-x-auto">
                {rules.isPending ? (
                  <div className="px-4 pb-4">
                    <SkeletonRows rows={7} />
                  </div>
                ) : rules.isError ? (
                  <SectionError error={rules.error} onRetry={() => void rules.refetch()} />
                ) : (rules.data?.rows.length ?? 0) === 0 ? (
                  <EmptyState compact title={copy.noRules} description="请扩大时间窗口或清除产品/方言筛选。" />
                ) : (
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th className="w-12 text-right">{copy.rank}</th>
                        <th>{copy.ruleCode}</th>
                        <th>{copy.ruleName}</th>
                        <th>{copy.severity}</th>
                        <th>{copy.hits}</th>
                        <th className="text-right">{copy.files}</th>
                        <th className="text-right">{copy.appealed}</th>
                        <th className="text-right">{copy.unmappedHits}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rules.data?.rows.map((row, index) => (
                        <tr key={`${row.rule_code}-${index}`}>
                          <td className="tnum text-right text-faint">{index + 1}</td>
                          <td>
                            <span className="mono text-[11px] text-ink">{row.rule_code}</span>
                          </td>
                          <td>
                            <span
                              className="mono block max-w-[260px] truncate text-[10.5px] text-faint"
                              title={row.rule_name ?? undefined}
                            >
                              {row.rule_name ?? '—'}
                            </span>
                          </td>
                          <td>
                            {row.severity_level ? (
                              <Badge severity={row.severity_level} size="sm">
                                {severityLabel(row.severity_level)}
                              </Badge>
                            ) : (
                              <Badge tone="muted" size="sm">
                                未映射
                              </Badge>
                            )}
                          </td>
                          <td>
                            <div className="flex items-center gap-2">
                              <span className="tnum w-10 text-right text-ink">
                                {formatInteger(row.hits)}
                              </span>
                              <span className="h-[3px] w-24 overflow-hidden rounded-full bg-[var(--track)]">
                                <span
                                  className="block h-full rounded-full bg-accent"
                                  style={{
                                    width: `${maxHits > 0 ? Math.max(2, (row.hits / maxHits) * 100) : 0}%`,
                                  }}
                                />
                              </span>
                            </div>
                          </td>
                          <td className="tnum text-right">{formatInteger(row.files)}</td>
                          <td className="tnum text-right">{formatInteger(row.appealed_hits)}</td>
                          <td className="text-right">
                            {row.unmapped_hits > 0 ? (
                              <span className="tnum text-warn-ink">{formatInteger(row.unmapped_hits)}</span>
                            ) : (
                              <span className="tnum text-muted">0</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              <div className="border-t border-line px-4 py-2 text-[10px] text-faint">
                热点榜基于 T2 日聚合；申诉命中默认不计入阻断口径。
              </div>
            </Card>
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
