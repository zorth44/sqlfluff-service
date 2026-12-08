import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { z } from 'zod';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowLeftRight,
  ArrowUpRight,
  CheckCircle2,
  Minus,
  Search,
  X,
} from 'lucide-react';
import type { DiffResponse, JobSummary, RuleDiff } from '@/api/types';
import { useJobDiff, useJobs, useSearch } from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useUrlFilters } from '@/lib/urlState';
import { useDebouncedValue } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatInteger, formatSigned } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import {
  SEVERITY_ORDER,
  severityLabel,
  severityRank,
  severityTotal,
} from '@/lib/severity';
import { Badge, jobStatusTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { FilterBar } from '@/components/data/FilterBar';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { SeverityBar } from '@/components/data/SeverityBar';

const copy = {
  eyebrow: 'QUALITY · T3 按需',
  base: '基线任务',
  target: '目标任务',
  baseHint: '选择参照批次（job_id）',
  targetHint: '选择待评估批次（job_id）',
  swap: '交换',
  selectTitle: '选择对比对象',
  selectDescription: '差异 = 目标批次 − 基线批次。支持从最近任务中选择，也可直接输入 job_id。',
  searchPlaceholder: '搜索 job_id、产品或用户',
  recentJobs: '最近任务',
  searchResults: '搜索结果',
  noMatches: '无匹配任务',
  freeText: '按回车使用输入的 job_id',
  clear: '清除',
  verdict: '结论',
  regression: '回归',
  improvement: '改善',
  neutral: '中性',
  regressionTitle: '回归：目标批次质量下降',
  improvementTitle: '改善：目标批次质量提升',
  neutralTitle: '中性：未发现显著变化',
  regressionBody: '目标批次相比基线出现更多或更严重的违规，请优先排查新增命中。',
  improvementBody: '目标批次的违规数量或严重级别低于基线，质量有所改善。',
  neutralBody: '两个批次的规则命中与严重级别分布没有显著差异。',
  severityDelta: '严重级别变化（目标 − 基线）',
  noDelta: '严重级别分布无变化',
  baseSeverity: '基线分布',
  targetSeverity: '目标分布',
  regressions: '回归规则（新增 / 恶化）',
  regressionsHint: '目标批次命中数高于基线',
  resolved: '已消除 / 改善',
  resolvedHint: '目标批次命中数低于基线',
  unchanged: '未变化规则',
  unchangedHint: '数量为两次任务规则聚合中未发生变化的规则条数。',
  ruleCode: '规则代码',
  severity: '严重级别',
  baseCount: '基线',
  targetCount: '目标',
  delta: '变化',
  files: '文件数',
  noRegressions: '未发现回归规则',
  noResolved: '未发现已消除规则',
  sameJob: '基线与目标不能是同一个任务',
  needBoth: '选择基线与目标任务后展示差异',
  needBothHint: '可粘贴 URL 参数 ?base=job-a&target=job-b 直接恢复对比视图。',
  failed: '差异加载失败',
  retry: '重试',
  notFound: '任务不存在，或该任务尚未生成规则聚合。',
  unchangedCount: (count: number) => `${formatInteger(count)} 条规则未发生变化`,
  baseLabel: (jobId: string) => `基线 · ${jobId}`,
  targetLabel: (jobId: string) => `目标 · ${jobId}`,
};

const diffSchema = z.object({
  base: z.string().default(''),
  target: z.string().default(''),
});

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    if (error.status === 404) return copy.notFound;
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

interface JobPickerProps {
  label: string;
  hint: string;
  value: string;
  onChange: (jobId: string) => void;
  recent: JobSummary[];
  recentLoading: boolean;
}

function JobPicker({ label, hint, value, onChange, recent, recentLoading }: JobPickerProps) {
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const debouncedQuery = useDebouncedValue(query, 180);
  const search = useSearch(open ? debouncedQuery : '');
  const trimmed = query.trim().toLowerCase();

  useEffect(() => {
    if (!open) {
      setQuery('');
      setActiveIndex(0);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (target && rootRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    return () => document.removeEventListener('pointerdown', onPointerDown, true);
  }, [open]);

  const options = useMemo(() => {
    const seen = new Set<string>();
    const merged: JobSummary[] = [];
    const push = (job: JobSummary) => {
      if (seen.has(job.job_id)) return;
      seen.add(job.job_id);
      merged.push(job);
    };
    for (const job of recent) {
      if (trimmed) {
        const haystack = `${job.job_id} ${job.product_name} ${job.user_id}`.toLowerCase();
        if (!haystack.includes(trimmed)) continue;
      }
      push(job);
      if (merged.length >= 8) break;
    }
    for (const job of search.data?.jobs ?? []) {
      push(job);
      if (merged.length >= 8) break;
    }
    return merged;
  }, [recent, search.data, trimmed]);

  useEffect(() => {
    setActiveIndex((previous) => Math.min(previous, Math.max(0, options.length - 1)));
  }, [options.length]);

  const selectedJob = useMemo(
    () => recent.find((job) => job.job_id === value) ?? null,
    [recent, value],
  );

  const select = (jobId: string) => {
    onChange(jobId);
    setOpen(false);
    setQuery('');
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (!open && (event.key === 'ArrowDown' || event.key === 'Enter')) {
      setOpen(true);
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((previous) => Math.min(previous + 1, options.length - 1));
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((previous) => Math.max(previous - 1, 0));
      return;
    }
    if (event.key === 'Enter') {
      event.preventDefault();
      const option = options[activeIndex];
      if (option) select(option.job_id);
      else if (query.trim()) select(query.trim());
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
    }
  };

  return (
    <div ref={rootRef} className="min-w-0">
      <div className="mb-1.5 flex items-baseline justify-between gap-2">
        <label className="text-[11px] font-medium text-muted" htmlFor={`${listId}-input`}>
          {label}
        </label>
        <span className="text-[10px] text-faint">{hint}</span>
      </div>
      <div className="relative">
        <Search
          size={12}
          strokeWidth={1.8}
          aria-hidden="true"
          className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-faint"
        />
        <input
          id={`${listId}-input`}
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={
            open && options[activeIndex] ? `${listId}-option-${activeIndex}` : undefined
          }
          value={open ? query : value}
          onChange={(event) => {
            setQuery(event.target.value);
            if (!open) setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={onKeyDown}
          placeholder={copy.searchPlaceholder}
          spellCheck={false}
          autoComplete="off"
          className={cn(
            'mono h-[32px] w-full rounded-[4px] border border-line-strong bg-panel pl-8 pr-8 text-[11.5px] text-ink outline-none transition-colors duration-[140ms] placeholder:font-sans placeholder:text-faint',
            'hover:border-[color-mix(in_srgb,var(--line-strong)_70%,var(--text-faint))] focus:border-accent focus:ring-2 focus:ring-accent-soft',
          )}
        />
        {value && !open && (
          <button
            type="button"
            onClick={() => onChange('')}
            aria-label={copy.clear}
            title={copy.clear}
            className="absolute right-1.5 top-1/2 inline-flex size-5 -translate-y-1/2 items-center justify-center rounded-[2px] text-faint transition-colors hover:bg-panel2 hover:text-ink"
          >
            <X size={11} strokeWidth={2} />
          </button>
        )}

        {open && (
          <div
            id={listId}
            role="listbox"
            aria-label={label}
            className="overlay-panel absolute inset-x-0 top-[calc(100%+4px)] z-40 max-h-[290px] overflow-y-auto p-1"
          >
            <div className="px-2 pb-1 pt-1">
              <span className="eyebrow">
                {trimmed.length >= 2 && (search.data?.jobs.length ?? 0) > 0
                  ? copy.searchResults
                  : copy.recentJobs}
              </span>
            </div>
            {recentLoading && options.length === 0 ? (
              <div className="space-y-2 px-2 py-2">
                <Skeleton className="h-7 w-full" />
                <Skeleton className="h-7 w-full" />
                <Skeleton className="h-7 w-full" />
              </div>
            ) : options.length === 0 ? (
              <div className="px-2 py-3 text-[11px] text-muted">
                <div>{copy.noMatches}</div>
                {query.trim() && (
                  <button
                    type="button"
                    onClick={() => select(query.trim())}
                    className="mt-1.5 block text-left text-[10.5px] text-accent-ink hover:underline"
                  >
                    {copy.freeText}：<span className="mono">{query.trim()}</span>
                  </button>
                )}
              </div>
            ) : (
              options.map((job, index) => (
                <button
                  key={job.job_id}
                  id={`${listId}-option-${index}`}
                  role="option"
                  aria-selected={index === activeIndex}
                  type="button"
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => select(job.job_id)}
                  className={cn(
                    'flex w-full items-center gap-2 rounded-[3px] px-2 py-1.5 text-left transition-colors duration-[140ms]',
                    index === activeIndex ? 'bg-accent-soft' : 'hover:bg-panel2',
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="mono truncate text-[10.5px] text-ink">{job.job_id}</div>
                    <div className="mt-0.5 flex items-center gap-2 text-[10px] text-faint">
                      <span className="truncate">{job.product_name || '—'}</span>
                      <span aria-hidden="true">·</span>
                      <span className="mono">{job.dialect}</span>
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <Badge tone={jobStatusTone(job.status)} size="sm" dot>
                      {zh.status.job[job.status]}
                    </Badge>
                    <span className="tnum text-[9.5px] text-faint">
                      {formatDateTime(job.src_created_at, { seconds: false })}
                    </span>
                  </div>
                </button>
              ))
            )}
            {query.trim() && options.length > 0 && (
              <button
                type="button"
                onClick={() => select(query.trim())}
                className="mt-1 w-full rounded-[3px] border-t border-line px-2 py-1.5 text-left text-[10px] text-faint transition-colors hover:text-ink"
              >
                {copy.freeText}：<span className="mono text-muted">{query.trim()}</span>
              </button>
            )}
          </div>
        )}
      </div>
      <div className="mt-1 min-h-[18px] text-[10px] text-faint">
        {selectedJob ? (
          <span className="inline-flex min-w-0 items-center gap-1.5">
            <span className="truncate">{selectedJob.product_name}</span>
            <span aria-hidden="true">·</span>
            <span className="mono">{selectedJob.dialect}</span>
            <span aria-hidden="true">·</span>
            <span className="mono truncate">{selectedJob.user_id}</span>
          </span>
        ) : value ? (
          <span className="mono truncate">{value}</span>
        ) : (
          <span>{hint}</span>
        )}
      </div>
    </div>
  );
}

function VerdictBanner({ data }: { data: DiffResponse }) {
  const tone =
    data.verdict === 'regression' ? 'danger' : data.verdict === 'improvement' ? 'ok' : 'neutral';
  const title =
    data.verdict === 'regression'
      ? copy.regressionTitle
      : data.verdict === 'improvement'
        ? copy.improvementTitle
        : copy.neutralTitle;
  const body =
    data.verdict === 'regression'
      ? copy.regressionBody
      : data.verdict === 'improvement'
        ? copy.improvementBody
        : copy.neutralBody;
  const Icon = tone === 'danger' ? AlertTriangle : tone === 'ok' ? CheckCircle2 : Minus;
  const deltaRows = SEVERITY_ORDER.flatMap((code) => {
    const value = data.delta[code.toLowerCase() as keyof DiffResponse['delta']];
    return value !== 0 ? [{ code, value }] : [];
  });
  const baseTotal = severityTotal(data.base.severity);
  const targetTotal = severityTotal(data.target.severity);

  return (
    <Card
      className={cn(
        'overflow-hidden',
        tone === 'danger' && 'border-[color-mix(in_srgb,var(--danger)_36%,transparent)]',
        tone === 'ok' && 'border-[color-mix(in_srgb,var(--ok)_36%,transparent)]',
      )}
    >
      <div
        className={cn(
          'flex flex-wrap items-start gap-3 border-b px-4 py-3.5',
          tone === 'danger'
            ? 'border-[color-mix(in_srgb,var(--danger)_28%,transparent)] bg-danger-soft'
            : tone === 'ok'
              ? 'border-[color-mix(in_srgb,var(--ok)_28%,transparent)] bg-ok-soft'
              : 'border-line bg-panel2',
        )}
      >
        <span
          className={cn(
            'mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-[5px] border',
            tone === 'danger'
              ? 'border-[color-mix(in_srgb,var(--danger)_32%,transparent)] text-danger-ink'
              : tone === 'ok'
                ? 'border-[color-mix(in_srgb,var(--ok)_32%,transparent)] text-ok-ink'
                : 'border-line-strong text-muted',
          )}
        >
          <Icon size={16} strokeWidth={1.9} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="eyebrow">
            {copy.verdict} · <span className="mono">{data.verdict}</span>
          </div>
          <h2
            className={cn(
              'mt-1 text-[14px] font-semibold leading-snug tracking-[-0.01em]',
              tone === 'danger' ? 'text-danger-ink' : tone === 'ok' ? 'text-ok-ink' : 'text-ink',
            )}
          >
            {title}
          </h2>
          <p className="mt-1 max-w-[80ch] text-[11.5px] leading-relaxed text-muted">{body}</p>
        </div>
        <div className="grid shrink-0 grid-cols-2 gap-2 text-right">
          <div className="panel-inset px-2.5 py-1.5">
            <div className="eyebrow">BASE</div>
            <div className="mono tnum mt-1 max-w-[180px] truncate text-[10.5px] text-muted" title={data.base.job_id}>
              {data.base.job_id}
            </div>
            <div className="tnum mt-0.5 text-[11px] text-ink">{formatInteger(baseTotal)}</div>
          </div>
          <div className="panel-inset px-2.5 py-1.5">
            <div className="eyebrow">TARGET</div>
            <div className="mono tnum mt-1 max-w-[180px] truncate text-[10.5px] text-muted" title={data.target.job_id}>
              {data.target.job_id}
            </div>
            <div className="tnum mt-0.5 text-[11px] text-ink">{formatInteger(targetTotal)}</div>
          </div>
        </div>
      </div>

      <div className="space-y-4 p-4">
        <div>
          <div className="eyebrow mb-2">{copy.severityDelta}</div>
          {deltaRows.length === 0 ? (
            <span className="text-[11px] text-muted">{copy.noDelta}</span>
          ) : (
            <div className="flex flex-wrap items-center gap-1.5">
              {deltaRows.map((row) => (
                <Badge key={row.code} severity={row.code} dot>
                  <span className="tnum">{formatSigned(row.value)}</span>
                  <span className="mono ml-1 text-[10px]">{row.code}</span>
                </Badge>
              ))}
            </div>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="panel-inset p-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="eyebrow">{copy.baseSeverity}</span>
              <span className="mono truncate text-[10px] text-faint" title={data.base.job_id}>
                {data.base.job_id}
              </span>
            </div>
            <SeverityBar counts={data.base.severity} showLegend />
          </div>
          <div className="panel-inset p-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="eyebrow">{copy.targetSeverity}</span>
              <span className="mono truncate text-[10px] text-faint" title={data.target.job_id}>
                {data.target.job_id}
              </span>
            </div>
            <SeverityBar counts={data.target.severity} showLegend />
          </div>
        </div>
      </div>
    </Card>
  );
}

function DiffGroup({
  title,
  hint,
  rows,
  kind,
  emptyLabel,
}: {
  title: string;
  hint: string;
  rows: RuleDiff[];
  kind: 'regression' | 'resolved';
  emptyLabel: string;
}) {
  const sorted = useMemo(
    () =>
      [...rows].sort((a, b) => {
        const rank = severityRank(a.severity_level) - severityRank(b.severity_level);
        if (rank !== 0) return rank;
        return Math.abs(b.target - b.base) - Math.abs(a.target - a.base);
      }),
    [rows],
  );

  return (
    <Card className="overflow-hidden">
      <CardHeader
        eyebrow={kind === 'regression' ? 'REGRESSIONS' : 'RESOLVED'}
        title={title}
        description={hint}
        actions={
          <Badge tone={kind === 'regression' ? 'danger' : 'ok'} size="sm" dot>
            {formatInteger(rows.length)}
          </Badge>
        }
      />
      <div className="overflow-x-auto">
        {sorted.length === 0 ? (
          <EmptyState
            compact
            icon={
              kind === 'regression' ? (
                <CheckCircle2 size={15} strokeWidth={1.7} />
              ) : (
                <Minus size={15} strokeWidth={1.7} />
              )
            }
            title={emptyLabel}
          />
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>{copy.ruleCode}</th>
                <th>{copy.severity}</th>
                <th className="text-right">{copy.baseCount}</th>
                <th className="text-right">{copy.targetCount}</th>
                <th className="text-right">{copy.delta}</th>
                <th className="text-right">{copy.files}</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((row) => {
                const delta = row.target - row.base;
                return (
                  <tr key={row.rule_code}>
                    <td>
                      <span className="mono text-[11px] text-ink">{row.rule_code}</span>
                    </td>
                    <td>
                      {row.severity_level ? (
                        <Badge severity={row.severity_level} size="sm" title={row.severity_level}>
                          {severityLabel(row.severity_level)}
                          <span className="mono ml-1 text-[9px] opacity-75">{row.severity_level}</span>
                        </Badge>
                      ) : (
                        <Badge tone="muted" size="sm">
                          未映射
                        </Badge>
                      )}
                    </td>
                    <td className="tnum text-right">{formatInteger(row.base)}</td>
                    <td className="tnum text-right text-ink">{formatInteger(row.target)}</td>
                    <td className="text-right">
                      <span
                        className={cn(
                          'tnum inline-flex items-center gap-0.5',
                          delta > 0 ? 'text-danger-ink' : 'text-ok-ink',
                        )}
                      >
                        {delta > 0 ? (
                          <ArrowUpRight size={11} strokeWidth={2} />
                        ) : (
                          <ArrowDownRight size={11} strokeWidth={2} />
                        )}
                        {formatSigned(delta)}
                      </span>
                    </td>
                    <td className="tnum text-right">{formatInteger(row.files)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </Card>
  );
}

export default function DiffPage() {
  const { value: filters, setValue: setFilters } = useUrlFilters(diffSchema);
  const base = filters.base.trim();
  const target = filters.target.trim();
  const sameJob = Boolean(base && target && base === target);

  const recentJobs = useJobs(
    { page: 1, page_size: 50, sort: 'created_at', order: 'desc' },
    { tier: 'T1' },
  );
  const diff = useJobDiff(base, target, { enabled: Boolean(base && target && !sameJob) });

  const recent = recentJobs.data?.items ?? [];

  const setBoth = (next: { base?: string; target?: string }) => {
    setFilters({ base: filters.base, target: filters.target, ...next });
  };

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.diff.title}</h1>
          <p className="page-desc">{zh.pages.diff.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <FreshnessBadge freshness={diff.data?.freshness} tier="T3" />
        </div>
      </div>

      <FilterBar>
        <div className="grid w-full gap-3 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] lg:items-end">
          <JobPicker
            label={copy.base}
            hint={copy.baseHint}
            value={base}
            onChange={(jobId) => setBoth({ base: jobId })}
            recent={recent}
            recentLoading={recentJobs.isPending}
          />
          <div className="flex items-center justify-center pb-[18px]">
            <Button
              variant="secondary"
              size="icon"
              onClick={() => setBoth({ base: target, target: base })}
              disabled={!base && !target}
              aria-label={copy.swap}
              title={copy.swap}
            >
              <ArrowLeftRight size={13} strokeWidth={1.9} />
            </Button>
          </div>
          <JobPicker
            label={copy.target}
            hint={copy.targetHint}
            value={target}
            onChange={(jobId) => setBoth({ target: jobId })}
            recent={recent}
            recentLoading={recentJobs.isPending}
          />
        </div>
      </FilterBar>

      <div className="mt-4 space-y-4">
        {sameJob && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2 text-[11px] leading-relaxed text-warn-ink"
          >
            <AlertTriangle size={12} strokeWidth={1.9} className="mt-0.5 shrink-0" />
            {copy.sameJob}
          </div>
        )}

        {!base || !target ? (
          <Card>
            <EmptyState
              icon={<ArrowLeftRight size={16} strokeWidth={1.7} />}
              title={copy.needBoth}
              description={copy.needBothHint}
            />
          </Card>
        ) : sameJob ? null : diff.isPending ? (
          <div className="space-y-4">
            <Card>
              <div className="space-y-4 p-4">
                <Skeleton className="h-[96px] w-full" />
                <div className="grid gap-4 sm:grid-cols-2">
                  <Skeleton className="h-[90px] w-full" />
                  <Skeleton className="h-[90px] w-full" />
                </div>
              </div>
            </Card>
            <div className="grid gap-4 xl:grid-cols-2">
              <Card>
                <div className="p-4">
                  <SkeletonRows rows={5} />
                </div>
              </Card>
              <Card>
                <div className="p-4">
                  <SkeletonRows rows={5} />
                </div>
              </Card>
            </div>
          </div>
        ) : diff.isError ? (
          <Card>
            <EmptyState
              icon={<AlertTriangle size={16} strokeWidth={1.7} />}
              title={copy.failed}
              description={errorText(diff.error)}
              action={
                <Button variant="secondary" size="sm" onClick={() => void diff.refetch()}>
                  {copy.retry}
                </Button>
              }
            />
          </Card>
        ) : diff.data ? (
          <>
            <VerdictBanner data={diff.data} />

            <div className="grid gap-4 xl:grid-cols-2">
              <DiffGroup
                title={copy.regressions}
                hint={copy.regressionsHint}
                rows={diff.data.regressions}
                kind="regression"
                emptyLabel={copy.noRegressions}
              />
              <DiffGroup
                title={copy.resolved}
                hint={copy.resolvedHint}
                rows={diff.data.resolved}
                kind="resolved"
                emptyLabel={copy.noResolved}
              />
            </div>

            <Card className="overflow-hidden">
              <CardContent className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <div className="eyebrow">{copy.unchanged}</div>
                  <div className="mt-1 text-[11.5px] text-muted">{copy.unchangedHint}</div>
                </div>
                <div className="text-right">
                  <div className="tnum text-[24px] font-medium leading-none tracking-[-0.02em] text-ink">
                    {formatInteger(diff.data.unchanged_count)}
                  </div>
                  <div className="mt-1 text-[10px] text-faint">条规则</div>
                </div>
              </CardContent>
            </Card>
          </>
        ) : null}
      </div>
    </div>
  );
}
