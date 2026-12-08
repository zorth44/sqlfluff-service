import { useMemo, useState } from 'react';
import { z } from 'zod';
import { AlertTriangle, ChevronRight, Info, Search, ShieldCheck } from 'lucide-react';
import type {
  AnalyticsWindow,
  RuleCatalogEntry,
  RuleGap,
  RuleMatch,
} from '@/api/types';
import { useRuleDetail, useRules, useRulesGaps } from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useUrlFilters } from '@/lib/urlState';
import { useDebouncedValue } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatInteger, formatRate } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { severityLabel } from '@/lib/severity';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import { InspectorDrawer } from '@/components/overlays/InspectorDrawer';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { Sparkline } from '@/components/charts/Sparkline';

const copy = {
  eyebrow: 'QUALITY · 规则目录',
  bannerTitle: '评估口径与缓存说明',
  bannerBody:
    'SQLFluff 在进程内缓存 RuleSeverityMapper，配置值 vs 评估值可能存在最多 10 分钟缓存延迟。规则目录接口同样按 10 分钟缓存。',
  bannerDialects:
    '方言匹配：exact 表示显式声明；ansi/all 通配所有方言。effective_dialects 展示每条规则实际适用的方言。',
  catalogTab: '规则目录',
  gapsTab: '覆盖率缺口分析',
  searchPlaceholder: '搜索规则代码或名称',
  activeFilter: '启用状态',
  allRules: '全部规则',
  activeOnly: '仅启用',
  inactiveOnly: '仅停用',
  ruleCode: '规则代码',
  ruleName: '规则名称',
  severity: '严重级别',
  effectiveDialects: '有效方言',
  active: '启用',
  inactive: '停用',
  inCatalog: '目录',
  missingCatalog: '目录缺失',
  usage: '使用情况',
  openDetail: '查看详情',
  rulesTotal: (count: number) => `共 ${formatInteger(count)} 条规则`,
  noRules: '无匹配规则',
  noRulesHint: '尝试清除搜索或切换启用状态筛选。',
  matchExact: 'exact',
  matchAll: 'all',
  matchAnsi: 'ansi',
  matchLegend: 'exact · 显式声明 / all · 通配所有方言 / ansi · 通过 ansi 通配',
  detailEyebrow: 'RULE · DETAIL',
  description: '规则说明',
  matchMatrix: '方言匹配矩阵',
  usageStats: '窗口内使用情况',
  hits: '命中',
  files: '影响文件',
  appealed: '申诉命中',
  unmapped: '未映射命中',
  byDay: '逐日命中',
  window: '窗口',
  updatedAt: '目录时间',
  detailFailed: '规则详情加载失败',
  gapsWindow: '统计窗口',
  gapFired: '触发但未映射规则',
  gapFiredHint: '出现在违规中，但规则目录缺失或严重级别为 NULL。',
  gapCatalog: '目录已启用但未触发',
  gapCatalogHint: '规则目录中已启用，但窗口内没有任何命中。',
  gapRequested: '作业请求但未触发',
  gapRequestedHint: '作业规则栈请求了该规则，但窗口内没有任何命中。',
  firedCount: '触发未映射',
  catalogCount: '目录未触发',
  requestedCount: '请求未触发',
  nullShare: 'NULL 严重级别占比',
  nullAppealed: 'NULL 已申诉数',
  nullShareHint: '未映射违规占全部违规的比例',
  nullAppealedHint: '严重级别为 NULL 且已申诉的违规',
  gapEmpty: '无缺口',
  gapEmptyHint: '该集合在所选窗口内为空。',
  gapsNote: '缺口分析基于所选窗口的规则命中与作业请求规则栈；未映射命中会以 UNKNOWN 级呈现。',
  loadFailed: '数据加载失败',
  retry: '重试',
  code: '代码',
  name: '名称',
  hitsCol: '命中',
  filesCol: '文件',
  noUsage: '窗口内暂无使用记录',
  selectedSeverity: '目录严重级别',
  activeState: '目录状态',
  inCatalogState: '目录归属',
  readModelNote: '规则目录为 T3 缓存读取；使用统计来自 T2 日聚合。',
};

const rulesSchema = z.object({
  tab: z.enum(['catalog', 'gaps']).default('catalog'),
  gapsWindow: z.enum(['7d', '14d', '30d', '90d']).default('30d'),
});

const WINDOWS: AnalyticsWindow[] = ['7d', '14d', '30d', '90d'];

const MATCH_TONE: Record<RuleMatch, BadgeTone> = {
  exact: 'accent',
  all: 'ok',
  ansi: 'warn',
};

const MATCH_TITLE: Record<RuleMatch, string> = {
  exact: '该方言在规则声明中显式列出',
  all: 'all 通配所有方言',
  ansi: '通过 ansi 通配所有方言',
};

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

function MatchBadge({ dialect, match }: { dialect: string; match: RuleMatch }) {
  return (
    <Badge tone={MATCH_TONE[match]} size="sm" title={MATCH_TITLE[match]}>
      <span className="mono text-[10px]">{dialect}</span>
      <span className="text-[9px] uppercase tracking-[0.04em] opacity-80">{match}</span>
    </Badge>
  );
}

function GapList({
  title,
  hint,
  rows,
  showSeverity = false,
}: {
  title: string;
  hint: string;
  rows: RuleGap[];
  showSeverity?: boolean;
}) {
  return (
    <Card className="flex min-h-[260px] flex-col overflow-hidden">
      <CardHeader
        eyebrow="GAP SET"
        title={title}
        description={hint}
        actions={
          <Badge tone={rows.length > 0 ? 'warn' : 'ok'} size="sm" dot>
            {formatInteger(rows.length)}
          </Badge>
        }
      />
      <div className="min-h-0 flex-1 overflow-auto">
        {rows.length === 0 ? (
          <EmptyState
            compact
            icon={<ShieldCheck size={15} strokeWidth={1.7} />}
            title={copy.gapEmpty}
            description={copy.gapEmptyHint}
          />
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>{copy.code}</th>
                <th>{copy.name}</th>
                {showSeverity && <th>{copy.severity}</th>}
                <th className="text-right">{copy.hitsCol}</th>
                <th className="text-right">{copy.filesCol}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={`${row.rule_code}-${row.severity_level ?? 'null'}-${index}`}>
                  <td>
                    <span className="mono text-[11px] text-ink">{row.rule_code}</span>
                  </td>
                  <td>
                    <span className="mono block max-w-[160px] truncate text-[10px] text-faint" title={row.rule_name ?? undefined}>
                      {row.rule_name ?? '—'}
                    </span>
                  </td>
                  {showSeverity && (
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
                  )}
                  <td className="tnum text-right">{formatInteger(row.hits ?? 0)}</td>
                  <td className="tnum text-right">{formatInteger(row.files ?? 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Card>
  );
}

function RuleDetailDrawer({
  ruleCode,
  onClose,
}: {
  ruleCode: string | null;
  onClose: () => void;
}) {
  const detail = useRuleDetail(ruleCode);
  const rule = detail.data?.rule;
  const usage = detail.data?.usage;

  return (
    <InspectorDrawer
      open={Boolean(ruleCode)}
      onClose={onClose}
      eyebrow={copy.detailEyebrow}
      title={rule?.rule_code ?? ruleCode ?? copy.usage}
      subtitle={rule?.rule_name ?? undefined}
      footer={
        <div className="flex items-center justify-between gap-2 text-[10px] text-faint">
          <span>{copy.readModelNote}</span>
          <span className="mono">{ruleCode ?? ''}</span>
        </div>
      }
    >
      {detail.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-5 w-32" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : detail.isError ? (
        <EmptyState
          compact
          icon={<AlertTriangle size={15} strokeWidth={1.7} />}
          title={copy.detailFailed}
          description={errorText(detail.error)}
          action={
            <Button variant="secondary" size="sm" onClick={() => void detail.refetch()}>
              {copy.retry}
            </Button>
          }
        />
      ) : rule ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-1.5">
            {rule.severity_level ? (
              <Badge severity={rule.severity_level}>{severityLabel(rule.severity_level)}</Badge>
            ) : (
              <Badge tone="muted">未映射严重级别</Badge>
            )}
            <Badge tone={rule.is_active ? 'ok' : 'muted'} dot>
              {rule.is_active ? copy.active : copy.inactive}
            </Badge>
            {!rule.in_catalog && (
              <Badge tone="danger" dot>
                {copy.missingCatalog}
              </Badge>
            )}
          </div>

          {rule.description && (
            <section>
              <div className="eyebrow mb-1">{copy.description}</div>
              <p className="text-[11.5px] leading-relaxed text-muted">{rule.description}</p>
            </section>
          )}

          <section>
            <div className="eyebrow mb-1.5">{copy.matchMatrix}</div>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(rule.matched_by).length === 0 ? (
                <span className="text-[11px] text-faint">—</span>
              ) : (
                Object.entries(rule.matched_by).map(([dialect, match]) => (
                  <MatchBadge key={dialect} dialect={dialect} match={match} />
                ))
              )}
            </div>
            <p className="mt-2 text-[10px] leading-relaxed text-faint">{copy.matchLegend}</p>
          </section>

          <section>
            <div className="eyebrow mb-1.5">{copy.usageStats}</div>
            <div className="grid grid-cols-2 gap-2">
              <div className="panel-inset px-2.5 py-2">
                <div className="text-[10px] text-faint">{copy.hits}</div>
                <div className="tnum mt-1 text-[16px] text-ink">{formatInteger(usage?.hits)}</div>
              </div>
              <div className="panel-inset px-2.5 py-2">
                <div className="text-[10px] text-faint">{copy.files}</div>
                <div className="tnum mt-1 text-[16px] text-ink">{formatInteger(usage?.files)}</div>
              </div>
              <div className="panel-inset px-2.5 py-2">
                <div className="text-[10px] text-faint">{copy.appealed}</div>
                <div className="tnum mt-1 text-[16px] text-ink">{formatInteger(usage?.appealed_hits)}</div>
              </div>
              <div className="panel-inset px-2.5 py-2">
                <div className="text-[10px] text-faint">{copy.unmapped}</div>
                <div
                  className={cn(
                    'tnum mt-1 text-[16px]',
                    (usage?.unmapped_hits ?? 0) > 0 ? 'text-warn-ink' : 'text-ink',
                  )}
                >
                  {formatInteger(usage?.unmapped_hits)}
                </div>
              </div>
            </div>
          </section>

          {usage?.by_day && usage.by_day.length > 0 && (
            <section>
              <div className="mb-1.5 flex items-center justify-between">
                <span className="eyebrow">{copy.byDay}</span>
                <span className="mono text-[10px] text-faint">{usage.window}</span>
              </div>
              <div className="panel-inset p-2">
                <Sparkline data={usage.by_day.map((point) => point.hits)} height={54} />
              </div>
            </section>
          )}

          <dl className="border-t border-line pt-3 text-[10px]">
            <div className="flex items-baseline justify-between gap-3 py-1">
              <dt className="text-faint">{copy.window}</dt>
              <dd className="mono text-muted">{usage?.window ?? '—'}</dd>
            </div>
            <div className="flex items-baseline justify-between gap-3 py-1">
              <dt className="text-faint">{copy.updatedAt}</dt>
              <dd className="mono text-muted">
                {formatDateTime(detail.data?.as_of, { includeZone: true })}
              </dd>
            </div>
          </dl>
        </div>
      ) : null}
    </InspectorDrawer>
  );
}

export default function RulesPage() {
  const { value: filters, setValue: setFilters } = useUrlFilters(rulesSchema);
  const [search, setSearch] = useState('');
  const debouncedSearch = useDebouncedValue(search, 160);
  const [activeFilter, setActiveFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [selectedRule, setSelectedRule] = useState<string | null>(null);

  const rules = useRules();
  const gaps = useRulesGaps(filters.gapsWindow, { enabled: filters.tab === 'gaps' });

  const catalog = rules.data?.items ?? [];
  const filtered = useMemo(() => {
    const needle = debouncedSearch.trim().toLowerCase();
    return catalog.filter((entry: RuleCatalogEntry) => {
      if (activeFilter === 'active' && !entry.is_active) return false;
      if (activeFilter === 'inactive' && entry.is_active) return false;
      if (!needle) return true;
      return (
        entry.rule_code.toLowerCase().includes(needle) ||
        (entry.rule_name ?? '').toLowerCase().includes(needle)
      );
    });
  }, [catalog, debouncedSearch, activeFilter]);

  const activeCount = useMemo(() => catalog.filter((rule) => rule.is_active).length, [catalog]);

  const gapTotals = useMemo(
    () => ({
      fired: gaps.data?.fired_unmapped.length ?? 0,
      catalog: gaps.data?.catalog_never_fired.length ?? 0,
      requested: gaps.data?.requested_never_fired.length ?? 0,
    }),
    [gaps.data],
  );

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.rules.title}</h1>
          <p className="page-desc">{zh.pages.rules.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <FreshnessBadge freshness={rules.data?.freshness} tier="T0" />
        </div>
      </div>

      <Card className="mb-4 overflow-hidden">
        <div className="flex items-start gap-3 border-l-2 border-accent bg-accent-soft px-4 py-3">
          <Info size={15} strokeWidth={1.8} className="mt-0.5 shrink-0 text-accent-ink" />
          <div className="min-w-0">
            <div className="text-[12px] font-medium text-ink">{copy.bannerTitle}</div>
            <p className="mt-1 text-[11px] leading-relaxed text-muted">{copy.bannerBody}</p>
            <p className="mt-1 text-[11px] leading-relaxed text-muted">{copy.bannerDialects}</p>
          </div>
        </div>
      </Card>

      <Tabs
        value={filters.tab}
        onValueChange={(value) => setFilters({ tab: value as typeof filters.tab })}
      >
        <TabsList className="px-1">
          <TabsTrigger value="catalog">{copy.catalogTab}</TabsTrigger>
          <TabsTrigger value="gaps">{copy.gapsTab}</TabsTrigger>
        </TabsList>

        <TabsContent value="catalog" className="mt-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder={copy.searchPlaceholder}
              aria-label={copy.searchPlaceholder}
              leading={<Search size={12} strokeWidth={1.8} />}
              containerClassName="w-[260px]"
            />
            <Select
              value={activeFilter}
              onChange={(event) =>
                setActiveFilter(event.target.value as 'all' | 'active' | 'inactive')
              }
              options={[
                { value: 'all', label: copy.allRules },
                { value: 'active', label: copy.activeOnly },
                { value: 'inactive', label: copy.inactiveOnly },
              ]}
              aria-label={copy.activeFilter}
              containerClassName="w-[128px]"
            />
            <span className="ml-auto inline-flex items-center gap-2 text-[10px] text-faint">
              <span className="tnum">{copy.rulesTotal(filtered.length)}</span>
              <span aria-hidden="true">·</span>
              <span className="tnum text-muted">
                {copy.active} {formatInteger(activeCount)}
              </span>
              <FreshnessBadge freshness={rules.data?.freshness} tier="T0" />
            </span>
          </div>

          <Card className="overflow-hidden">
            <div className="overflow-x-auto">
              {rules.isPending ? (
                <div className="p-4">
                  <SkeletonRows rows={8} />
                </div>
              ) : rules.isError ? (
                <EmptyState
                  icon={<AlertTriangle size={15} strokeWidth={1.7} />}
                  title={copy.loadFailed}
                  description={errorText(rules.error)}
                  action={
                    <Button variant="secondary" size="sm" onClick={() => void rules.refetch()}>
                      {copy.retry}
                    </Button>
                  }
                />
              ) : filtered.length === 0 ? (
                <EmptyState
                  compact
                  icon={<Search size={15} strokeWidth={1.7} />}
                  title={copy.noRules}
                  description={copy.noRulesHint}
                />
              ) : (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>{copy.ruleCode}</th>
                      <th>{copy.ruleName}</th>
                      <th>{copy.severity}</th>
                      <th>{copy.effectiveDialects}</th>
                      <th>{copy.active}</th>
                      <th>{copy.inCatalog}</th>
                      <th aria-label={copy.openDetail} />
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((entry) => (
                      <tr
                        key={entry.rule_code}
                        onClick={() => setSelectedRule(entry.rule_code)}
                        className="cursor-pointer"
                      >
                        <td>
                          <button
                            type="button"
                            onClick={(event) => {
                              event.stopPropagation();
                              setSelectedRule(entry.rule_code);
                            }}
                            className="mono text-[11px] text-ink underline-offset-2 hover:text-accent-ink hover:underline"
                          >
                            {entry.rule_code}
                          </button>
                        </td>
                        <td>
                          <span
                            className="mono block max-w-[260px] truncate text-[10.5px] text-faint"
                            title={entry.rule_name ?? undefined}
                          >
                            {entry.rule_name ?? '—'}
                          </span>
                        </td>
                        <td>
                          {entry.severity_level ? (
                            <Badge severity={entry.severity_level} size="sm">
                              {severityLabel(entry.severity_level)}
                            </Badge>
                          ) : (
                            <Badge tone="muted" size="sm" title="severity_level IS NULL → UNKNOWN">
                              未映射
                            </Badge>
                          )}
                        </td>
                        <td>
                          {entry.effective_dialects.length === 0 ? (
                            <span className="text-[10px] text-faint">—</span>
                          ) : (
                            <div className="flex flex-wrap gap-1">
                              {entry.effective_dialects.map((dialect) => (
                                <MatchBadge
                                  key={dialect}
                                  dialect={dialect}
                                  match={entry.matched_by[dialect] ?? 'exact'}
                                />
                              ))}
                            </div>
                          )}
                        </td>
                        <td>
                          <Badge tone={entry.is_active ? 'ok' : 'muted'} size="sm" dot>
                            {entry.is_active ? copy.active : copy.inactive}
                          </Badge>
                        </td>
                        <td>
                          {entry.in_catalog ? (
                            <Badge tone="neutral" size="sm">
                              已收录
                            </Badge>
                          ) : (
                            <Badge tone="danger" size="sm">
                              {copy.missingCatalog}
                            </Badge>
                          )}
                        </td>
                        <td className="w-8 text-right">
                          <ChevronRight size={12} strokeWidth={1.8} className="ml-auto text-faint" />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div className="border-t border-line px-4 py-2 text-[10px] text-faint">
              {copy.matchLegend}
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="gaps" className="mt-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div
              className="inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5"
              role="group"
              aria-label={copy.gapsWindow}
            >
              {WINDOWS.map((window) => (
                <SegmentButton
                  key={window}
                  active={filters.gapsWindow === window}
                  title={window}
                  onClick={() => setFilters({ gapsWindow: window })}
                >
                  {window}
                </SegmentButton>
              ))}
            </div>
            <span className="ml-auto">
              <FreshnessBadge freshness={gaps.data?.freshness} tier="T2" />
            </span>
          </div>

          {gaps.isPending ? (
            <div className="space-y-3">
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                {Array.from({ length: 5 }, (_, index) => (
                  <Skeleton key={index} className="h-[64px] w-full" />
                ))}
              </div>
              <div className="grid gap-4 xl:grid-cols-3">
                {Array.from({ length: 3 }, (_, index) => (
                  <Skeleton key={index} className="h-[260px] w-full" />
                ))}
              </div>
            </div>
          ) : gaps.isError ? (
            <Card>
              <EmptyState
                icon={<AlertTriangle size={15} strokeWidth={1.7} />}
                title={copy.loadFailed}
                description={errorText(gaps.error)}
                action={
                  <Button variant="secondary" size="sm" onClick={() => void gaps.refetch()}>
                    {copy.retry}
                  </Button>
                }
              />
            </Card>
          ) : gaps.data ? (
            <div className="space-y-4">
              <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
                <div className="panel-inset px-3 py-2.5">
                  <div className="eyebrow">{copy.firedCount}</div>
                  <div
                    className={cn(
                      'tnum mt-1.5 text-[20px] font-medium leading-none',
                      gapTotals.fired > 0 ? 'text-danger-ink' : 'text-ok-ink',
                    )}
                  >
                    {formatInteger(gapTotals.fired)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">规则目录缺失 / NULL 级别</div>
                </div>
                <div className="panel-inset px-3 py-2.5">
                  <div className="eyebrow">{copy.catalogCount}</div>
                  <div
                    className={cn(
                      'tnum mt-1.5 text-[20px] font-medium leading-none',
                      gapTotals.catalog > 0 ? 'text-warn-ink' : 'text-ink',
                    )}
                  >
                    {formatInteger(gapTotals.catalog)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">已启用但零命中</div>
                </div>
                <div className="panel-inset px-3 py-2.5">
                  <div className="eyebrow">{copy.requestedCount}</div>
                  <div
                    className={cn(
                      'tnum mt-1.5 text-[20px] font-medium leading-none',
                      gapTotals.requested > 0 ? 'text-accent-ink' : 'text-ink',
                    )}
                  >
                    {formatInteger(gapTotals.requested)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">作业请求但零命中</div>
                </div>
                <div className="panel-inset px-3 py-2.5">
                  <div className="eyebrow">{copy.nullShare}</div>
                  <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-ink">
                    {formatRate(gaps.data.null_severity_share)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">{copy.nullShareHint}</div>
                </div>
                <div className="panel-inset px-3 py-2.5">
                  <div className="eyebrow">{copy.nullAppealed}</div>
                  <div
                    className={cn(
                      'tnum mt-1.5 text-[20px] font-medium leading-none',
                      gaps.data.null_appealed_count > 0 ? 'text-warn-ink' : 'text-ink',
                    )}
                  >
                    {formatInteger(gaps.data.null_appealed_count)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">{copy.nullAppealedHint}</div>
                </div>
              </div>

              <div className="grid gap-4 xl:grid-cols-3">
                <GapList
                  title={copy.gapFired}
                  hint={copy.gapFiredHint}
                  rows={gaps.data.fired_unmapped}
                />
                <GapList
                  title={copy.gapCatalog}
                  hint={copy.gapCatalogHint}
                  rows={gaps.data.catalog_never_fired}
                  showSeverity
                />
                <GapList
                  title={copy.gapRequested}
                  hint={copy.gapRequestedHint}
                  rows={gaps.data.requested_never_fired}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-faint">
                <span>{copy.gapsNote}</span>
                <span className="mono">{gaps.data.window}</span>
              </div>
            </div>
          ) : null}
        </TabsContent>
      </Tabs>

      <RuleDetailDrawer ruleCode={selectedRule} onClose={() => setSelectedRule(null)} />
    </div>
  );
}
