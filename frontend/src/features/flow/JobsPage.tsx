import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { z } from 'zod';
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
} from '@tanstack/react-table';
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  Download,
  Save,
  Search,
  SlidersHorizontal,
  Trash2,
  X,
} from 'lucide-react';
import {
  downloadJobsCsv,
  saveDownload,
  useCreateSavedView,
  useDeleteSavedView,
  useJobs,
  useSavedViews,
} from '@/api/queries';
import {
  JOB_STATUSES,
  SUBMISSION_TYPES,
  type JobSort,
  type JobStatus,
  type JobSummary,
  type JobsQuery,
  type SavedView,
  type SubmissionType,
} from '@/api/types';
import { Badge, jobStatusTone, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { FilterBar, type FilterChipSpec } from '@/components/data/FilterBar';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { Input } from '@/components/ui/Input';
import { Pagination } from '@/components/data/Pagination';
import { Select } from '@/components/ui/Select';
import { SeverityBar } from '@/components/data/SeverityBar';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { useLocalStorageState } from '@/lib/hooks';
import { parseUrlFilters, serializeFilters, useUrlFilters } from '@/lib/urlState';
import { formatAgeSeconds, formatDurationSec, formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { JobDetailDrawer } from './JobDetailDrawer';
import {
  DebouncedTextInput,
  MultiSelect,
  Segmented,
  ToggleChip,
  WINDOW_ITEMS,
  createdFromForWindow,
  describeError,
  ensureDownload,
} from './shared';

/* ------------------------------------------------------------------ */
/* URL filter schema                                                  */
/* ------------------------------------------------------------------ */

const JOB_SORT_VALUES = [
  'created_at',
  'updated_at',
  'blocking',
  'violations',
  'tasks',
  'failure_rate',
] as const;

const SORT_OPTIONS: Array<{ value: JobSort; label: string }> = [
  { value: 'created_at', label: '创建时间' },
  { value: 'updated_at', label: '更新时间' },
  { value: 'blocking', label: '阻断级违规' },
  { value: 'violations', label: '违规总数' },
  { value: 'tasks', label: '任务数' },
  { value: 'failure_rate', label: '失败率' },
];

const jobsFilterSchema = z.object({
  status: z.array(z.enum(JOB_STATUSES)).default([]),
  submission_type: z.enum(SUBMISSION_TYPES).optional(),
  dialect: z.string().default(''),
  product_name: z.string().default(''),
  user_id: z.string().default(''),
  boc_batch_number: z.string().default(''),
  boc_task_number: z.string().default(''),
  text: z.string().default(''),
  window: z.enum(['7d', '14d', '31d']).default('7d'),
  only_problematic: z.boolean().default(false),
  sort: z.enum(JOB_SORT_VALUES).default('created_at'),
  order: z.enum(['asc', 'desc']).default('desc'),
  page: z.coerce.number().int().min(1).max(10_000).default(1),
  page_size: z.coerce.number().int().min(10).max(100).default(50),
});

type JobsFilters = z.infer<typeof jobsFilterSchema>;

type Density = 'compact' | 'comfortable';

const DENSITY_OPTIONS: Array<{ value: Density; label: string }> = [
  { value: 'compact', label: '紧凑' },
  { value: 'comfortable', label: '舒适' },
];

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

function stuckLabel(kind: string): string {
  switch (kind) {
    case 'expansion_lease_expired':
      return '展开租约过期';
    case 'expansion_lease_null':
      return '展开租约为空';
    case 'finalizing':
      return '收尾滞后';
    case 'accepted_too_long':
      return '受理过久';
    default:
      return '卡滞';
  }
}

/* ------------------------------------------------------------------ */
/* Page                                                               */
/* ------------------------------------------------------------------ */

export default function JobsPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const routeParams = useParams<{ jobId?: string }>();
  const { toast } = useToast();

  const { value: filters, defaults, setValue, reset } = useUrlFilters(jobsFilterSchema);
  const [density, setDensity] = useLocalStorageState<Density>('ops.jobs.density', 'compact');
  const [textDraft, setTextDraft] = useState(filters.text);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [viewsOpen, setViewsOpen] = useState(false);
  const [viewName, setViewName] = useState('');
  const [exporting, setExporting] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  const searchRef = useRef<HTMLInputElement>(null);
  const viewsRef = useRef<HTMLDivElement>(null);

  const createdFrom = useMemo(() => createdFromForWindow(filters.window), [filters.window]);

  const params = useMemo<JobsQuery>(
    () => ({
      status: filters.status.length > 0 ? filters.status : undefined,
      submission_type: filters.submission_type,
      dialect: filters.dialect || undefined,
      product_name: filters.product_name || undefined,
      user_id: filters.user_id || undefined,
      boc_batch_number: filters.boc_batch_number || undefined,
      boc_task_number: filters.boc_task_number || undefined,
      text: filters.text || undefined,
      created_from: createdFrom,
      only_problematic: filters.only_problematic || undefined,
      sort: filters.sort,
      order: filters.order,
      page: filters.page,
      page_size: filters.page_size,
    }),
    [filters, createdFrom],
  );

  const jobsQuery = useJobs(params);
  const jobs = jobsQuery.data?.items ?? [];
  const total = jobsQuery.data?.total ?? 0;
  const envelope = jobsQuery.data;
  const activeJobId = routeParams.jobId ?? null;

  const viewsQuery = useSavedViews('jobs');
  const createView = useCreateSavedView();
  const deleteView = useDeleteSavedView();

  /* -- search draft sync ------------------------------------------- */

  useEffect(() => {
    setTextDraft(filters.text);
  }, [filters.text]);

  useEffect(() => {
    if (textDraft === filters.text) return;
    const timer = window.setTimeout(() => setValue({ text: textDraft }), 300);
    return () => window.clearTimeout(timer);
  }, [textDraft, filters.text, setValue]);

  /* -- saved views outside click ---------------------------------- */

  useEffect(() => {
    if (!viewsOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (target && viewsRef.current?.contains(target)) return;
      setViewsOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setViewsOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [viewsOpen]);

  /* -- row navigation and keyboard -------------------------------- */

  const openJob = useCallback(
    (jobId: string) => {
      navigate({
        pathname: `/jobs/${encodeURIComponent(jobId)}`,
        search: location.search,
      });
    },
    [navigate, location.search],
  );

  const closeJob = useCallback(() => {
    navigate({ pathname: '/jobs', search: location.search }, { replace: true });
  }, [navigate, location.search]);

  useEffect(() => {
    setActiveIndex(0);
  }, [filters]);

  useEffect(() => {
    setActiveIndex((index) => Math.min(index, Math.max(0, jobs.length - 1)));
  }, [jobs.length]);

  useEffect(() => {
    if (jobs.length === 0) return;
    document.getElementById(`jobs-row-${activeIndex}`)?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex, jobs.length]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      if (document.querySelector('[data-ops-modal="true"], [role="dialog"][aria-modal="true"]')) return;

      if (event.key === '/') {
        event.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if (event.key === 'Enter') {
        if (jobs.length === 0) return;
        event.preventDefault();
        document.getElementById(`jobs-row-${activeIndex}`)?.focus();
        openJob(jobs[activeIndex]?.job_id ?? jobs[0].job_id);
        return;
      }
      if (event.key !== 'j' && event.key !== 'k') return;
      if (jobs.length === 0) return;
      event.preventDefault();
      setActiveIndex((index) =>
        event.key === 'j'
          ? Math.min(jobs.length - 1, index + 1)
          : Math.max(0, index - 1),
      );
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [jobs, activeIndex, openJob]);

  /* -- sorting ---------------------------------------------------- */

  const changeSort = (next: JobSort) => {
    setValue({ sort: next, order: filters.sort === next && filters.order === 'desc' ? 'asc' : 'desc' });
  };

  /* -- saved views ------------------------------------------------ */

  const currentQuery = useMemo(() => {
    const source = filters as unknown as Record<string, unknown>;
    const base = defaults as unknown as Record<string, unknown>;
    const query: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(source)) {
      if (key === 'page') continue;
      if (JSON.stringify(value) === JSON.stringify(base[key])) continue;
      if (value === '' || value === undefined || value === null) continue;
      if (Array.isArray(value) && value.length === 0) continue;
      query[key] = value;
    }
    return query;
  }, [filters, defaults]);

  const applyView = (view: SavedView) => {
    const search = serializeFilters(view.query, defaults as unknown as Record<string, unknown>);
    const parsed = parseUrlFilters(search, jobsFilterSchema);
    setValue(parsed);
    setViewsOpen(false);
    toast({ variant: 'info', title: `已载入视图「${view.name}」` });
  };

  const saveView = () => {
    const name = viewName.trim();
    if (!name) return;
    createView.mutate(
      { module: 'jobs', name, query: currentQuery },
      {
        onSuccess: (view) => {
          setViewName('');
          toast({ variant: 'success', title: `已保存视图「${view.name}」` });
        },
        onError: (error) =>
          toast({ variant: 'error', title: '保存视图失败', description: describeError(error) }),
      },
    );
  };

  const removeView = (view: SavedView) => {
    deleteView.mutate(view.id, {
      onSuccess: () => toast({ variant: 'info', title: `已删除视图「${view.name}」` }),
      onError: (error) =>
        toast({ variant: 'error', title: '删除视图失败', description: describeError(error) }),
    });
  };

  /* -- CSV export ------------------------------------------------- */

  const exportParams = useMemo<JobsQuery>(
    () => ({
      status: params.status,
      submission_type: params.submission_type,
      dialect: params.dialect,
      product_name: params.product_name,
      user_id: params.user_id,
      boc_batch_number: params.boc_batch_number,
      boc_task_number: params.boc_task_number,
      text: params.text,
      created_from: params.created_from,
      only_problematic: params.only_problematic,
      sort: params.sort,
      order: params.order,
    }),
    [params],
  );

  const handleExport = async () => {
    setExporting(true);
    try {
      const result = await downloadJobsCsv(exportParams);
      await ensureDownload(result);
      saveDownload(result, 'jobs.csv');
      toast({
        variant: 'success',
        title: 'CSV 导出已开始下载',
        description: '仅聚合行；流式生成，服务端上限 50,000 行。',
      });
    } catch (error) {
      toast({ variant: 'error', title: '导出失败', description: describeError(error) });
    } finally {
      setExporting(false);
    }
  };

  /* -- filter chips ----------------------------------------------- */

  const advancedActive = useMemo(
    () =>
      [
        filters.dialect,
        filters.product_name,
        filters.user_id,
        filters.boc_batch_number,
        filters.boc_task_number,
        filters.submission_type,
      ].filter(Boolean).length,
    [filters],
  );

  useEffect(() => {
    if (advancedActive > 0) setAdvancedOpen(true);
  }, [advancedActive]);

  const showAdvanced = advancedOpen;

  const chips = useMemo<FilterChipSpec[]>(() => {
    const items: FilterChipSpec[] = [];
    if (filters.text) {
      items.push({
        key: 'text',
        label: '搜索',
        value: filters.text,
        onRemove: () => setValue({ text: '' }),
      });
    }
    for (const status of filters.status) {
      items.push({
        key: `status-${status}`,
        label: '状态',
        value: `${status} · ${zh.status.job[status]}`,
        onRemove: () => setValue({ status: filters.status.filter((item) => item !== status) }),
      });
    }
    if (filters.window !== '7d') {
      items.push({
        key: 'window',
        label: '窗口',
        value: filters.window,
        onRemove: () => setValue({ window: '7d' }),
      });
    }
    if (filters.only_problematic) {
      items.push({
        key: 'only_problematic',
        label: '仅问题任务',
        value: 'only_problematic',
        onRemove: () => setValue({ only_problematic: false }),
      });
    }
    if (filters.submission_type) {
      items.push({
        key: 'submission_type',
        label: '提交类型',
        value: filters.submission_type,
        onRemove: () => setValue({ submission_type: undefined }),
      });
    }
    const advancedSpecs: Array<{ key: keyof JobsFilters; label: string }> = [
      { key: 'dialect', label: '方言' },
      { key: 'product_name', label: '产品' },
      { key: 'user_id', label: '用户' },
      { key: 'boc_batch_number', label: 'BOC 批次' },
      { key: 'boc_task_number', label: 'BOC 任务号' },
    ];
    for (const spec of advancedSpecs) {
      const value = filters[spec.key];
      if (typeof value === 'string' && value) {
        items.push({
          key: spec.key,
          label: spec.label,
          value,
          onRemove: () => setValue({ [spec.key]: '' } as Partial<JobsFilters>),
        });
      }
    }
    return items;
  }, [filters, setValue]);

  /* -- table ------------------------------------------------------ */

  const columns = useMemo<ColumnDef<JobSummary>[]>(
    () => [
      {
        id: 'job',
        header: 'JOB',
        cell: ({ row }) => {
          const job = row.original;
          return (
            <div className="min-w-0">
              <div className="mono truncate text-[11px] text-ink" title={job.job_id}>
                {job.job_id}
              </div>
              <div className="mt-0.5 flex min-w-0 items-center gap-1.5 text-[10px] text-faint">
                <span className="truncate" title={job.product_name}>
                  {job.product_name || '—'}
                </span>
                <span className="mono truncate" title={job.user_id}>
                  {job.user_id}
                </span>
                {job.boc_batch_number && (
                  <span className="mono truncate" title={job.boc_batch_number}>
                    BOC {job.boc_batch_number}
                  </span>
                )}
              </div>
            </div>
          );
        },
      },
      {
        id: 'status',
        header: '状态',
        cell: ({ row }) => {
          const job = row.original;
          return (
            <div className="flex max-w-[190px] flex-wrap items-center gap-1">
              <Badge tone={jobStatusTone(job.status)} size="sm" dot={!job.is_terminal} title={job.status}>
                {zh.status.job[job.status]}
              </Badge>
              {job.cancelled && (
                <Badge tone="muted" size="sm">
                  已取消
                </Badge>
              )}
              {job.finalizing && (
                <Badge
                  tone="accent"
                  size="sm"
                  title={`收尾已持续 ${formatDurationSec(job.finalizing_for_s)}`}
                >
                  收尾中
                </Badge>
              )}
              {job.stuck && (
                <Badge tone="danger" size="sm" title={job.stuck.detail}>
                  {stuckLabel(job.stuck.kind)}
                </Badge>
              )}
            </div>
          );
        },
      },
      {
        id: 'tasks',
        header: '任务',
        cell: ({ row }) => {
          const job = row.original;
          const done = Math.max(
            0,
            job.tasks.total - job.tasks.pending - job.tasks.in_progress,
          );
          const pct =
            job.tasks.total > 0 ? Math.min(100, Math.round((done / job.tasks.total) * 100)) : 0;
          return (
            <div className="w-[124px]">
              <div className="flex items-center justify-between text-[10px]">
                <span className="tnum text-ink">
                  {formatInteger(done)}/{formatInteger(job.tasks.total)}
                </span>
                <span className="tnum text-faint">{pct}%</span>
              </div>
              <div className="mt-1 h-[3px] overflow-hidden rounded-full bg-[var(--track)]">
                <div className="h-full bg-accent" style={{ width: `${pct}%` }} />
              </div>
              <div className="mt-0.5 truncate text-[9.5px] text-faint">
                失败 {formatInteger(job.tasks.failure)} · 跳过 {formatInteger(job.tasks.skipped_invalid)}
              </div>
            </div>
          );
        },
      },
      {
        id: 'severity',
        header: '违规',
        cell: ({ row }) => {
          const job = row.original;
          return (
            <div className="w-[132px]">
              <SeverityBar counts={job.severity} height={4} />
              <div className="mt-1 flex items-center justify-between text-[9.5px] text-faint">
                <span>
                  blocking{' '}
                  <span
                    className="tnum"
                    style={{
                      color:
                        job.severity.blocking > 0
                          ? 'var(--sev-critical-ink)'
                          : 'var(--text-faint)',
                    }}
                  >
                    {formatInteger(job.severity.blocking)}
                  </span>
                </span>
                <span className="tnum">{formatInteger(job.files_with_violations)} 文件</span>
              </div>
            </div>
          );
        },
      },
      {
        id: 'context',
        header: '上下文',
        cell: ({ row }) => {
          const job = row.original;
          return (
            <div className="flex max-w-[150px] flex-col items-start gap-0.5">
              <span className="mono text-[10px] text-muted">{job.dialect}</span>
              <span className="mono text-[9.5px] text-faint">{job.submission_type}</span>
              {job.failure_class && (
                <Badge
                  tone={FAILURE_TONE[job.failure_class] ?? 'neutral'}
                  size="sm"
                  title={job.failure_class}
                >
                  <span className="mono">{job.failure_class}</span>
                  <span className="ml-1 text-[9.5px]">{failureLabel(job.failure_class)}</span>
                </Badge>
              )}
            </div>
          );
        },
      },
      {
        id: 'time',
        header: '时间',
        cell: ({ row }) => {
          const job = row.original;
          return (
            <div className="whitespace-nowrap">
              <div className="tnum text-[10.5px] text-muted">
                {formatAgeSeconds(job.created_age_s)}
              </div>
              <div className="mono text-[9.5px] text-faint">
                {formatDateTime(job.src_created_at, { seconds: false })}
              </div>
              <div className="mono text-[9px] text-faint">
                upd {formatDateTime(job.src_updated_at, { seconds: false })}
              </div>
            </div>
          );
        },
      },
    ],
    [],
  );

  const table = useReactTable({
    data: jobs,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getRowId: (row) => row.job_id,
  });

  const headerClass = (columnId: string): string => {
    if (columnId === 'job') return 'w-[26%]';
    if (columnId === 'status') return 'w-[17%]';
    if (columnId === 'tasks') return 'w-[13%]';
    if (columnId === 'severity') return 'w-[14%]';
    if (columnId === 'context') return 'w-[14%]';
    return 'w-[12%]';
  };

  const rowPadding = density === 'compact' ? 'py-1' : 'py-1.5';

  return (
    <div className="page">
      <header className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">FLOW · JOB EXPLORER</div>
          <h1 className="page-title">{zh.pages.jobs.title}</h1>
          <p className="page-desc">{zh.pages.jobs.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <FreshnessBadge freshness={envelope?.freshness ?? null} stale={jobsQuery.isError} />
          <span className="mono text-[10px] text-faint">服务端排序 · 页式分页</span>
        </div>
      </header>

      <FilterBar
        chips={chips}
        onClearAll={() => reset()}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div ref={viewsRef} className="relative">
              <Button
                variant="secondary"
                size="sm"
                leadingIcon={<Save size={12} strokeWidth={1.9} />}
                aria-expanded={viewsOpen}
                onClick={() => setViewsOpen((previous) => !previous)}
              >
                视图
                <span className="tnum ml-1 text-[10px] text-faint">
                  {viewsQuery.data?.items.length ?? 0}
                </span>
              </Button>
              {viewsOpen && (
                <div className="overlay-panel absolute right-0 top-[calc(100%+4px)] z-40 w-[304px] animate-[ops-rise_var(--dur)_var(--ease)] p-2">
                  <div className="eyebrow mb-1.5">已保存视图 · /views</div>
                  {viewsQuery.isLoading ? (
                    <div className="px-2 py-2 text-[10.5px] text-faint">载入中…</div>
                  ) : viewsQuery.isError && !viewsQuery.data ? (
                    <div className="px-2 py-2 text-[10.5px] text-danger-ink">
                      {describeError(viewsQuery.error)}
                    </div>
                  ) : (viewsQuery.data?.items.length ?? 0) === 0 ? (
                    <div className="px-2 py-2 text-[10.5px] text-faint">
                      尚无保存视图；筛选后可命名保存。
                    </div>
                  ) : (
                    <ul className="max-h-56 overflow-y-auto">
                      {viewsQuery.data?.items.map((view) => (
                        <li key={view.id} className="group flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => applyView(view)}
                            className="flex min-w-0 flex-1 items-center gap-1.5 rounded-[3px] px-2 py-1.5 text-left text-[11.5px] text-muted transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
                          >
                            <span className="min-w-0 flex-1 truncate">{view.name}</span>
                            {view.is_shared && (
                              <Badge tone="neutral" size="sm">
                                共享
                              </Badge>
                            )}
                            <span className="mono text-[9.5px] text-faint">
                              {Object.keys(view.query).length}
                            </span>
                          </button>
                          <button
                            type="button"
                            onClick={() => removeView(view)}
                            title={`删除视图「${view.name}」`}
                            aria-label={`删除视图「${view.name}」`}
                            className="inline-flex size-5 shrink-0 items-center justify-center rounded-[2px] text-faint opacity-0 transition-opacity hover:bg-panel2 hover:text-danger-ink focus-visible:opacity-100 group-hover:opacity-100"
                          >
                            <Trash2 size={10} strokeWidth={1.9} />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="mt-2 border-t border-line pt-2">
                    <div className="eyebrow mb-1.5">保存当前筛选</div>
                    <div className="flex items-center gap-1.5">
                      <Input
                        value={viewName}
                        onChange={(event) => setViewName(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            event.preventDefault();
                            saveView();
                          }
                        }}
                        placeholder="视图名称"
                        aria-label="视图名称"
                        containerClassName="min-w-0 flex-1"
                      />
                      <Button
                        size="sm"
                        variant="primary"
                        loading={createView.isPending}
                        disabled={!viewName.trim()}
                        onClick={saveView}
                      >
                        保存
                      </Button>
                    </div>
                    <p className="mt-1 text-[10px] text-faint">保存筛选条件（不含页码）。</p>
                  </div>
                </div>
              )}
            </div>

            <Segmented
              value={density}
              options={DENSITY_OPTIONS}
              onChange={(next) => setDensity(next)}
              ariaLabel="行密度"
            />

            <Button
              variant="secondary"
              size="sm"
              loading={exporting}
              leadingIcon={<Download size={12} strokeWidth={1.9} />}
              onClick={() => void handleExport()}
            >
              CSV
            </Button>
          </div>
        }
      >
        <Input
          ref={searchRef}
          value={textDraft}
          onChange={(event) => setTextDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== 'Enter') return;
            event.preventDefault();
            setValue({ text: textDraft });
          }}
          placeholder="搜索 Job ID / 产品 / 用户 / BOC"
          aria-label="搜索 Job"
          leading={<Search size={12} strokeWidth={1.9} />}
          containerClassName="w-[248px]"
          trailing={
            textDraft ? (
              <button
                type="button"
                onClick={() => {
                  setTextDraft('');
                  setValue({ text: '' });
                }}
                aria-label={zh.common.clear}
                title={zh.common.clear}
                className="mr-1 inline-flex size-5 items-center justify-center rounded-[2px] text-faint hover:bg-panel2 hover:text-ink"
              >
                <X size={10} strokeWidth={2} />
              </button>
            ) : undefined
          }
        />

        <MultiSelect
          label="状态"
          options={JOB_STATUSES.map((status) => ({
            value: status,
            label: `${status} · ${zh.status.job[status]}`,
          }))}
          selected={filters.status}
          onChange={(next) => setValue({ status: next as JobStatus[] })}
        />

        <Segmented
          value={filters.window}
          options={WINDOW_ITEMS}
          onChange={(window) => setValue({ window })}
          ariaLabel="时间窗口"
        />

        <ToggleChip
          active={filters.only_problematic}
          onClick={() => setValue({ only_problematic: !filters.only_problematic })}
          title="仅保留有违规或失败的任务"
        >
          仅问题任务
        </ToggleChip>

        <button
          type="button"
          onClick={() => setAdvancedOpen((previous) => !previous)}
          aria-expanded={showAdvanced}
          className={cn(
            'inline-flex h-[30px] items-center gap-1.5 rounded-[4px] border px-2 text-[11px] transition-colors duration-[140ms]',
            showAdvanced
              ? 'border-[color-mix(in_srgb,var(--accent)_40%,transparent)] bg-accent-soft text-accent-ink'
              : 'border-line-strong bg-panel text-muted hover:text-ink',
          )}
        >
          <SlidersHorizontal size={11} strokeWidth={1.8} aria-hidden="true" />
          更多筛选
          {advancedActive > 0 && (
            <span className="tnum rounded-[2px] bg-panel px-1 text-[9.5px] text-accent-ink">
              {advancedActive}
            </span>
          )}
          <ChevronDown
            size={11}
            strokeWidth={1.8}
            aria-hidden="true"
            className={cn('transition-transform duration-[140ms]', showAdvanced && 'rotate-180')}
          />
        </button>

        {showAdvanced && (
          <div className="flex w-full flex-wrap items-end gap-2 border-t border-[color-mix(in_srgb,var(--line)_65%,transparent)] pt-2">
            <DebouncedTextInput
              value={filters.dialect}
              onCommit={(next) => setValue({ dialect: next })}
              placeholder="方言 hive / gbase8a"
              ariaLabel="方言"
              mono
              containerClassName="w-[160px]"
            />
            <DebouncedTextInput
              value={filters.product_name}
              onCommit={(next) => setValue({ product_name: next })}
              placeholder="产品名称"
              ariaLabel="产品"
              containerClassName="w-[160px]"
            />
            <DebouncedTextInput
              value={filters.user_id}
              onCommit={(next) => setValue({ user_id: next })}
              placeholder="用户 ID"
              ariaLabel="用户"
              mono
              containerClassName="w-[140px]"
            />
            <DebouncedTextInput
              value={filters.boc_batch_number}
              onCommit={(next) => setValue({ boc_batch_number: next })}
              placeholder="BOC 批次号"
              ariaLabel="BOC 批次号"
              mono
              containerClassName="w-[150px]"
            />
            <DebouncedTextInput
              value={filters.boc_task_number}
              onCommit={(next) => setValue({ boc_task_number: next })}
              placeholder="BOC 任务号"
              ariaLabel="BOC 任务号"
              mono
              containerClassName="w-[140px]"
            />
            <Select
              aria-label="提交类型"
              value={filters.submission_type ?? ''}
              onChange={(event) =>
                setValue({
                  submission_type: event.target.value
                    ? (event.target.value as SubmissionType)
                    : undefined,
                })
              }
              options={[
                { value: '', label: '全部提交类型' },
                { value: 'SINGLE_FILE', label: 'SINGLE_FILE · 单文件' },
                { value: 'ZIP_ARCHIVE', label: 'ZIP_ARCHIVE · 压缩包' },
              ]}
              containerClassName="w-[190px]"
            />
          </div>
        )}
      </FilterBar>

      <Card className="mt-4 min-w-0 overflow-hidden">
        <CardHeader
          eyebrow="FLOW · JOB GRID"
          title="Job 网格"
          description="服务端排序与分页；点击行打开检查器，筛选状态保留在 URL。"
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <FreshnessBadge freshness={envelope?.freshness ?? null} stale={jobsQuery.isError} />
              <Select
                aria-label="排序字段"
                value={filters.sort}
                onChange={(event) => changeSort(event.target.value as JobSort)}
                options={SORT_OPTIONS.map((option) => ({
                  value: option.value,
                  label: option.label,
                }))}
                containerClassName="w-[132px]"
              />
              <Button
                size="icon"
                variant="secondary"
                aria-label={filters.order === 'desc' ? '当前降序，切换为升序' : '当前升序，切换为降序'}
                title={filters.order === 'desc' ? '降序' : '升序'}
                onClick={() => setValue({ order: filters.order === 'desc' ? 'asc' : 'desc' })}
              >
                {filters.order === 'desc' ? (
                  <ArrowDown size={12} strokeWidth={1.9} />
                ) : (
                  <ArrowUp size={12} strokeWidth={1.9} />
                )}
              </Button>
            </div>
          }
        />

        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line px-3 py-1.5 text-[10px] text-faint">
          <span className="tnum">
            共 <span className="text-muted">{formatInteger(total)}</span> 条
          </span>
          <span className="mono">{filters.page_size}/页</span>
          <span className="mono">page {filters.page}</span>
          {jobsQuery.isFetching && <span className="text-accent-ink">刷新中…</span>}
          {jobsQuery.isError && envelope && (
            <span className="text-warn-ink">刷新失败 · 显示缓存</span>
          )}
          <span className="ml-auto hidden items-center gap-1 md:flex">
            <span className="kbd">j</span>
            <span className="kbd">k</span>
            移动
            <span className="kbd ml-1">↵</span>
            打开
            <span className="kbd ml-1">/</span>
            搜索
          </span>
        </div>

        {jobsQuery.isLoading && !envelope ? (
          <div className="space-y-1 p-3" aria-hidden="true">
            {Array.from({ length: 9 }, (_, index) => (
              <Skeleton key={index} className="h-7 w-full" />
            ))}
          </div>
        ) : jobsQuery.isError && !envelope ? (
          <div className="px-4 py-12 text-center">
            <div className="text-[12.5px] font-medium text-ink">Job 列表载入失败</div>
            <div className="mt-1 text-[11px] text-muted">{describeError(jobsQuery.error)}</div>
            <Button
              className="mt-3"
              size="sm"
              variant="secondary"
              onClick={() => void jobsQuery.refetch()}
            >
              {zh.common.retry}
            </Button>
          </div>
        ) : jobs.length === 0 ? (
          <EmptyState
            title="无匹配 Job"
            description="当前筛选没有结果。清空筛选或扩大时间窗口后再试。"
            action={
              <Button size="sm" variant="secondary" onClick={() => reset()}>
                {zh.common.clearAll}
              </Button>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left" aria-label="Job 列表">
              <thead>
                {table.getHeaderGroups().map((headerGroup) => (
                  <tr key={headerGroup.id}>
                    {headerGroup.headers.map((header) => (
                      <th
                        key={header.id}
                        scope="col"
                        className={cn(
                          'border-b border-line px-2.5 py-2 text-[10px] font-medium uppercase tracking-[0.1em] text-faint',
                          headerClass(header.column.id),
                        )}
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                      </th>
                    ))}
                  </tr>
                ))}
              </thead>
              <tbody>
                {table.getRowModel().rows.map((row, index) => {
                  const job = row.original;
                  const isActive = index === activeIndex;
                  const isOpen = activeJobId === job.job_id;
                  return (
                    <tr
                      key={row.id}
                      id={`jobs-row-${index}`}
                      tabIndex={isActive ? 0 : -1}
                      aria-selected={isActive}
                      onFocus={() => setActiveIndex(index)}
                      onClick={(event) => {
                        event.currentTarget.focus();
                        openJob(job.job_id);
                      }}
                      className={cn(
                        'cursor-pointer border-b border-line outline-none transition-colors duration-[100ms] last:border-b-0',
                        isActive ? 'bg-accent-soft' : 'hover:bg-[var(--hover-overlay)]',
                        isOpen && 'shadow-[inset_2px_0_0_var(--accent)]',
                      )}
                      style={{ height: density === 'compact' ? 32 : 40 }}
                    >
                      {row.getVisibleCells().map((cell) => (
                        <td key={cell.id} className={cn('px-2.5 align-middle', rowPadding)}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </td>
                      ))}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="border-t border-line px-3">
          <Pagination
            page={filters.page}
            pageSize={filters.page_size}
            total={total}
            hasNext={envelope?.has_next}
            onPageChange={(page) => setValue({ page }, { resetPage: false })}
            onPageSizeChange={(pageSize) => setValue({ page_size: pageSize, page: 1 })}
          />
        </div>
      </Card>

      {activeJobId && <JobDetailDrawer jobId={activeJobId} onClose={closeJob} />}
    </div>
  );
}
