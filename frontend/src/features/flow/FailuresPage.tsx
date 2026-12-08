import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { z } from 'zod';
import { AlertTriangle, Ban, RefreshCw, RotateCcw, X } from 'lucide-react';
import {
  useFailures,
  useFailureSummary,
  useRetryFailures,
  useRetryPreflight,
} from '@/api/queries';
import { newOperationId } from '@/api/client';
import {
  FAILURE_CLASSES,
  type FailureClass,
  type FailureItem,
  type FailuresQuery,
  type RetryPreflightResponse,
  type RetryResult,
  type TopError,
} from '@/api/types';
import { useAuth } from '@/auth/AuthProvider';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { FilterBar, type FilterChipSpec } from '@/components/data/FilterBar';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { Pagination } from '@/components/data/Pagination';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import {
  FailureClusterCard,
  type FailureCluster,
} from '@/components/domain/FailureClusterCard';
import {
  ConfirmActionDialog,
  type ConfirmResultTable,
  type ConfirmStateRow,
} from '@/components/overlays/ConfirmActionDialog';
import { useUrlFilters } from '@/lib/urlState';
import { formatDurationMs, formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import {
  DebouncedTextInput,
  MultiSelect,
  Segmented,
  ToggleChip,
  WINDOW_ITEMS,
  createdFromForWindow,
  describeError,
  normalizeErrorSignature,
} from './shared';

/* ------------------------------------------------------------------ */
/* Schema and taxonomy                                                */
/* ------------------------------------------------------------------ */

const failuresFilterSchema = z.object({
  failure_class: z.array(z.enum(FAILURE_CLASSES)).default([]),
  job_id: z.string().default(''),
  product_name: z.string().default(''),
  user_id: z.string().default(''),
  dialect: z.string().default(''),
  window: z.enum(['7d', '14d', '31d']).default('7d'),
  retryable_only: z.boolean().default(false),
  page: z.coerce.number().int().min(1).max(10_000).default(1),
  page_size: z.coerce.number().int().min(10).max(100).default(50),
});

const MAX_BATCH = 100;

const TRUE_FAILURE_CLASSES: FailureClass[] = [
  'PERMANENT',
  'LEASE_LOST',
  'TIMEOUT',
  'INFRA',
  'CANCELLED',
  'UNKNOWN',
];

const SKIPPED_CLASS: FailureClass = 'SKIPPED_INVALID_SQL';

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

function classCode(item: FailureItem): string {
  return item.failure_class ?? 'UNKNOWN';
}

function warningText(warning: string): string {
  switch (warning) {
    case 'RETRY_DELETES_VIOLATIONS':
      return zh.failures.retryWarnings.RETRY_DELETES_VIOLATIONS;
    case 'JOB_STATUS_BECOMES_PROCESSING':
      return zh.failures.retryWarnings.JOB_STATUS_BECOMES_PROCESSING;
    case 'CANCELLED_TASKS_WILL_RERUN':
      return zh.failures.retryWarnings.CANCELLED_TASKS_WILL_RERUN;
    default:
      return warning;
  }
}

/* ------------------------------------------------------------------ */
/* Page                                                               */
/* ------------------------------------------------------------------ */

export default function FailuresPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const isOperator = auth.hasPermission('mutate.task');
  const mutationsEnabled = auth.meta?.mutations_enabled !== false;

  const { value: filters, setValue, reset } = useUrlFilters(failuresFilterSchema);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [signature, setSignature] = useState<TopError | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [preflight, setPreflight] = useState<RetryPreflightResponse | null>(null);
  const [retryResult, setRetryResult] = useState<RetryResult | null>(null);
  const [operationId, setOperationId] = useState('');
  const [dialogOpen, setDialogOpen] = useState(false);
  const [retryError, setRetryError] = useState<string | null>(null);

  const headerCheckboxRef = useRef<HTMLInputElement>(null);

  const createdFrom = useMemo(() => createdFromForWindow(filters.window), [filters.window]);

  const params = useMemo<FailuresQuery>(
    () => ({
      failure_class: filters.failure_class.length > 0 ? filters.failure_class : undefined,
      job_id: filters.job_id || undefined,
      product_name: filters.product_name || undefined,
      user_id: filters.user_id || undefined,
      dialect: filters.dialect || undefined,
      created_from: createdFrom,
      retryable_only: filters.retryable_only || undefined,
      page: filters.page,
      page_size: filters.page_size,
    }),
    [filters, createdFrom],
  );

  const failuresQuery = useFailures(params);
  const summaryQuery = useFailureSummary(filters.window);
  const preflightMutation = useRetryPreflight();
  const retryMutation = useRetryFailures();

  const envelope = failuresQuery.data;
  const items = envelope?.items ?? [];
  const summary = summaryQuery.data;
  const total = envelope?.total ?? 0;

  const visibleItems = useMemo(() => {
    if (!signature) return items;
    const key = normalizeErrorSignature(signature.message);
    return items.filter((item) =>
      [item.last_error, item.error_message].some(
        (message) => normalizeErrorSignature(message) === key,
      ),
    );
  }, [items, signature]);

  const visibleIds = useMemo(() => visibleItems.map((item) => item.task_id), [visibleItems]);
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id));
  const someVisibleSelected = visibleIds.some((id) => selected.has(id));

  useEffect(() => {
    const element = headerCheckboxRef.current;
    if (element) element.indeterminate = someVisibleSelected && !allVisibleSelected;
  }, [someVisibleSelected, allVisibleSelected]);

  useEffect(() => {
    setSelected(new Set());
    setActiveIndex(0);
  }, [
    filters.failure_class,
    filters.job_id,
    filters.product_name,
    filters.user_id,
    filters.dialect,
    filters.window,
    filters.retryable_only,
  ]);

  useEffect(() => {
    setActiveIndex((index) => Math.min(index, Math.max(0, visibleItems.length - 1)));
  }, [visibleItems.length]);

  useEffect(() => {
    if (visibleItems.length === 0) return;
    document.getElementById(`failure-row-${activeIndex}`)?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex, visibleItems.length]);

  /* -- selection -------------------------------------------------- */

  const toggleTask = useCallback(
    (taskId: string) => {
      if (!selected.has(taskId) && selected.size >= MAX_BATCH) {
        toast({
          variant: 'warning',
          title: '单批最多 100 项',
          description: '请先提交或清除部分选择。',
        });
        return;
      }
      setSelected((previous) => {
        const next = new Set(previous);
        if (next.has(taskId)) next.delete(taskId);
        else next.add(taskId);
        return next;
      });
    },
    [selected, toast],
  );

  const selectVisible = useCallback(() => {
    if (visibleIds.length === 0) return;
    if (allVisibleSelected) {
      setSelected((previous) => {
        const next = new Set(previous);
        for (const id of visibleIds) next.delete(id);
        return next;
      });
      return;
    }
    const missing = visibleIds.filter((id) => !selected.has(id));
    if (missing.length === 0) return;
    const room = MAX_BATCH - selected.size;
    if (room <= 0) {
      toast({
        variant: 'warning',
        title: '单批最多 100 项',
        description: '请先提交或清除部分选择。',
      });
      return;
    }
    const toAdd = missing.slice(0, room);
    if (toAdd.length < missing.length) {
      toast({
        variant: 'info',
        title: '已达单批上限',
        description: `仅添加前 ${room} 项；单批上限 100 项。`,
      });
    }
    setSelected((previous) => {
      const next = new Set(previous);
      for (const id of toAdd) next.add(id);
      return next;
    });
  }, [visibleIds, allVisibleSelected, selected, toast]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      if (document.querySelector('[data-ops-modal="true"], [role="dialog"][aria-modal="true"]')) return;

      const key = event.key.toLowerCase();
      if (key === 'x') {
        event.preventDefault();
        if (event.shiftKey) {
          selectVisible();
          return;
        }
        const current = visibleItems[activeIndex];
        if (current) toggleTask(current.task_id);
        return;
      }
      if (key === 'j' || key === 'k') {
        if (visibleItems.length === 0) return;
        event.preventDefault();
        setActiveIndex((index) =>
          key === 'j'
            ? Math.min(visibleItems.length - 1, index + 1)
            : Math.max(0, index - 1),
        );
        return;
      }
      if (event.key === 'Enter') {
        const current = visibleItems[activeIndex];
        if (!current) return;
        event.preventDefault();
        document.getElementById(`failure-row-${activeIndex}`)?.focus();
        toggleTask(current.task_id);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [visibleItems, activeIndex, selectVisible, toggleTask]);

  /* -- signature filter ------------------------------------------- */

  const applySignature = (error: TopError) => {
    const same =
      signature !== null &&
      normalizeErrorSignature(signature.message) === normalizeErrorSignature(error.message);
    if (same) {
      setSignature(null);
      return;
    }
    setSignature(error);
    const code = error.class;
    if (code && (FAILURE_CLASSES as readonly string[]).includes(code)) {
      setValue({ failure_class: [code as FailureClass], page: 1 });
    } else {
      setValue({ page: 1 });
    }
  };

  const toggleClass = (code: FailureClass) => {
    const active = filters.failure_class.includes(code);
    setValue({
      failure_class: active
        ? filters.failure_class.filter((item) => item !== code)
        : [...filters.failure_class, code],
    });
  };

  /* -- retry workflow --------------------------------------------- */

  const startPreflight = useCallback(
    (taskIds: string[]) => {
      if (!isOperator) return;
      if (!mutationsEnabled) {
        toast({
          variant: 'warning',
          title: '写操作已禁用',
          description: 'OPS_MUTATIONS_ENABLED=false（MUTATIONS_DISABLED）。',
        });
        return;
      }
      const unique = [...new Set(taskIds)].slice(0, MAX_BATCH);
      if (unique.length === 0) return;
      setPreflight(null);
      setRetryResult(null);
      setRetryError(null);
      setDialogOpen(false);
      const opId = newOperationId();
      setOperationId(opId);
      preflightMutation.mutate(
        { task_ids: unique },
        {
          onSuccess: (response) => {
            setPreflight(response);
            setDialogOpen(true);
          },
          onError: (error) =>
            toast({
              variant: 'error',
              title: '重试预检失败',
              description: describeError(error),
            }),
        },
      );
    },
    [isOperator, mutationsEnabled, preflightMutation, toast],
  );

  const retryClass = (code: FailureClass) => {
    if (!isOperator) return;
    if (!mutationsEnabled) {
      toast({
        variant: 'warning',
        title: '写操作已禁用',
        description: 'OPS_MUTATIONS_ENABLED=false（MUTATIONS_DISABLED）。',
      });
      return;
    }
    const loaded = items
      .filter((item) => classCode(item) === code && item.retryable)
      .map((item) => item.task_id);
    setValue({ failure_class: [code], page: 1 });
    setSignature(null);
    if (loaded.length === 0) {
      toast({
        variant: 'info',
        title: `已筛选 ${code}`,
        description: '当前页没有可重试任务；请翻页或扩大时间窗口。',
      });
      return;
    }
    startPreflight(loaded);
  };

  const handleRetryDialogOpenChange = (open: boolean) => {
    if (open) return;
    setDialogOpen(false);
    setRetryError(null);
    if (retryResult) {
      setPreflight(null);
      setRetryResult(null);
    }
  };

  const handleRetry = () => {
    if (!preflight) return;
    const ids = preflight.eligible.map((item) => item.task_id);
    if (ids.length === 0) {
      setRetryError('预检结果中没有可重试任务。');
      return;
    }
    if (!operationId) {
      setRetryError('缺少 operation_id，请关闭后重新预检。');
      return;
    }
    setRetryError(null);
    retryMutation.mutate(
      { task_ids: ids, operation_id: operationId, confirm: true },
      {
        onSuccess: (result) => {
          setRetryResult(result);
          const submitted = new Set(result.submitted);
          setSelected((previous) => {
            const next = new Set(previous);
            for (const id of submitted) next.delete(id);
            return next;
          });
          const submittedCount = result.submitted.length;
          const failedCount = result.failed_submissions.length;
          const variant =
            failedCount === 0 ? 'success' : submittedCount === 0 ? 'error' : 'warning';
          toast({
            variant,
            title:
              failedCount === 0
                ? `已提交 ${formatInteger(submittedCount)} 项重试`
                : submittedCount === 0
                  ? '重试提交失败'
                  : `部分任务已提交（${formatInteger(submittedCount)} 项）`,
            description: [
              `${formatInteger(failedCount)} 项提交失败`,
              `耗时 ${formatDurationMs(result.duration_ms)}`,
              result.audit_id !== null ? `audit #${result.audit_id}` : null,
            ]
              .filter(Boolean)
              .join(' · '),
            action:
              result.audit_id !== null
                ? { label: '查看审计记录', href: `/trust/audit?focus=${result.audit_id}` }
                : undefined,
          });
        },
        onError: (error) => setRetryError(describeError(error)),
      },
    );
  };

  /* -- presentation ----------------------------------------------- */

  const clusterFor = (code: FailureClass): FailureCluster => {
    const loaded = items.filter((item) => classCode(item) === code);
    const top = summary?.top_errors.find(
      (error) => (error.class ?? 'UNKNOWN') === code,
    );
    // top_errors is capped to the ten most frequent signatures, so low-volume
    // classes (notably CANCELLED / SKIPPED_INVALID_SQL) may miss it entirely.
    // Fall back to any loaded task's stored error text so the server-provided
    // Chinese marker (e.g. “任务已取消…”) still reaches the cluster card.
    const sampleMessage =
      loaded
        .map((item) => item.last_error ?? item.error_message)
        .find((message) => Boolean(message?.trim())) ?? '';
    return {
      failure_class: code,
      count: summary?.by_class[code] ?? 0,
      message: top?.message || sampleMessage,
      affected_products: [...new Set(loaded.map((item) => item.product_name).filter(Boolean))].slice(0, 4),
      sample_task_ids: loaded.slice(0, 3).map((item) => item.task_id),
    };
  };

  const loadedRetryableFor = (code: FailureClass): number =>
    items.filter((item) => classCode(item) === code && item.retryable).length;

  const chips = useMemo<FilterChipSpec[]>(() => {
    const next: FilterChipSpec[] = [];
    for (const code of filters.failure_class) {
      next.push({
        key: `class-${code}`,
        label: '失败类别',
        value: `${code} · ${failureLabel(code)}`,
        onRemove: () =>
          setValue({ failure_class: filters.failure_class.filter((item) => item !== code) }),
      });
    }
    if (filters.window !== '7d') {
      next.push({
        key: 'window',
        label: '窗口',
        value: filters.window,
        onRemove: () => setValue({ window: '7d' }),
      });
    }
    if (filters.retryable_only) {
      next.push({
        key: 'retryable_only',
        label: '仅可重试',
        value: 'retryable_only',
        onRemove: () => setValue({ retryable_only: false }),
      });
    }
    if (filters.job_id) {
      next.push({
        key: 'job_id',
        label: 'Job',
        value: filters.job_id,
        onRemove: () => setValue({ job_id: '' }),
      });
    }
    if (filters.product_name) {
      next.push({
        key: 'product_name',
        label: '产品',
        value: filters.product_name,
        onRemove: () => setValue({ product_name: '' }),
      });
    }
    if (filters.user_id) {
      next.push({
        key: 'user_id',
        label: '用户',
        value: filters.user_id,
        onRemove: () => setValue({ user_id: '' }),
      });
    }
    if (filters.dialect) {
      next.push({
        key: 'dialect',
        label: '方言',
        value: filters.dialect,
        onRemove: () => setValue({ dialect: '' }),
      });
    }
    if (signature) {
      next.push({
        key: 'signature',
        label: '错误签名',
        value:
          signature.message.length > 48
            ? `${signature.message.slice(0, 48)}…`
            : signature.message,
        onRemove: () => setSignature(null),
      });
    }
    return next;
  }, [filters, setValue, signature]);

  const retryLiveState: ConfirmStateRow[] = preflight
    ? [
        { label: '请求任务', value: formatInteger(preflight.requested), mono: true },
        { label: '可重试', value: formatInteger(preflight.eligible.length), mono: true },
        {
          label: '不可重试',
          value: formatInteger(preflight.ineligible.length),
          mono: true,
          tone: preflight.ineligible.length > 0 ? 'warn' : 'default',
        },
        ...Object.entries(preflight.by_class).map(([code, count]) => ({
          label: `类别 · ${code}`,
          value: formatInteger(count),
          mono: true,
        })),
      ]
    : [];

  const retryConsequences = useMemo(() => {
    const warnings =
      preflight && preflight.warnings.length > 0
        ? preflight.warnings
        : ['RETRY_DELETES_VIOLATIONS', 'JOB_STATUS_BECOMES_PROCESSING', 'CANCELLED_TASKS_WILL_RERUN'];
    return [...warnings.map((warning) => warningText(String(warning))), '提交后不可撤销，并写入审计日志。'];
  }, [preflight]);

  const retryResultTable: ConfirmResultTable | null = retryResult
    ? {
        columns: [
          { key: 'task', label: zh.overlay.confirmAction.task },
          { key: 'result', label: zh.overlay.confirmAction.result },
          { key: 'reason', label: zh.overlay.confirmAction.reason },
        ],
        rows: [
          ...retryResult.submitted.map((taskId) => ({
            task: <span className="mono text-[10px]">{taskId}</span>,
            result: (
              <Badge tone="ok" size="sm">
                {zh.failures.submitted}
              </Badge>
            ),
            reason: '—',
          })),
          ...retryResult.failed_submissions.map((failure) => ({
            task: <span className="mono text-[10px]">{failure.task_id}</span>,
            result: (
              <Badge tone="danger" size="sm">
                {zh.failures.failedSubmissions}
              </Badge>
            ),
            reason: failure.reason,
          })),
        ],
      }
    : null;

  const refreshing = failuresQuery.isFetching || summaryQuery.isFetching;
  const refreshAll = () => {
    void failuresQuery.refetch();
    void summaryQuery.refetch();
  };

  const topErrors = summary?.top_errors ?? [];

  return (
    <div className="page">
      <header className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">FLOW · FAILURE TRIAGE</div>
          <h1 className="page-title">{zh.pages.failures.title}</h1>
          <p className="page-desc">
            {zh.pages.failures.description}
            <span className="ml-1 text-muted">
              跳过无效 SQL（SKIPPED_INVALID_SQL）与真实失败分开展示，不计入失败率。
            </span>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <FreshnessBadge freshness={envelope?.freshness ?? null} stale={failuresQuery.isError} />
          {isOperator ? (
            <Badge tone="accent" size="sm" dot>
              operator · 可重试
            </Badge>
          ) : (
            <Badge tone="muted" size="sm">
              只读 · 重试需操作员
            </Badge>
          )}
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

      <FilterBar
        chips={chips}
        onClearAll={() => {
          reset();
          setSignature(null);
        }}
      >
        <MultiSelect
          label="失败类别"
          options={FAILURE_CLASSES.map((code) => ({
            value: code,
            label: `${code} · ${failureLabel(code)}`,
          }))}
          selected={filters.failure_class}
          onChange={(next) => setValue({ failure_class: next as FailureClass[] })}
          menuWidthClassName="w-[268px]"
        />
        <Segmented
          value={filters.window}
          options={WINDOW_ITEMS}
          onChange={(window) => setValue({ window })}
          ariaLabel="时间窗口"
        />
        <ToggleChip
          active={filters.retryable_only}
          onClick={() => setValue({ retryable_only: !filters.retryable_only })}
          title="仅保留 status=FAILURE 的可重试任务"
        >
          仅可重试
        </ToggleChip>
        <DebouncedTextInput
          value={filters.job_id}
          onCommit={(next) => setValue({ job_id: next })}
          placeholder="Job ID"
          ariaLabel="Job ID"
          mono
          containerClassName="w-[170px]"
        />
        <DebouncedTextInput
          value={filters.product_name}
          onCommit={(next) => setValue({ product_name: next })}
          placeholder="产品名称"
          ariaLabel="产品"
          containerClassName="w-[140px]"
        />
        <DebouncedTextInput
          value={filters.user_id}
          onCommit={(next) => setValue({ user_id: next })}
          placeholder="用户 ID"
          ariaLabel="用户"
          mono
          containerClassName="w-[130px]"
        />
        <DebouncedTextInput
          value={filters.dialect}
          onCommit={(next) => setValue({ dialect: next })}
          placeholder="方言"
          ariaLabel="方言"
          mono
          containerClassName="w-[110px]"
        />
      </FilterBar>

      <section className="mt-4" aria-label="失败分类">
        <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
          <div>
            <div className="eyebrow">FAILURES · TAXONOMY</div>
            <h2 className="mt-0.5 text-[14px] font-semibold tracking-[-0.01em] text-ink">
              失败分类
            </h2>
          </div>
          <div className="flex items-center gap-2 text-[10px] text-faint">
            <FreshnessBadge freshness={summary?.freshness ?? null} />
            <span className="mono">窗口 {filters.window} · 全量计数</span>
          </div>
        </div>
        <p className="mb-2 text-[10px] leading-relaxed text-faint">
          卡片计数为窗口全量聚合；影响产品与样本任务来自当前页。点击复选框可按类别筛选表格，点击重试仅作用于当前页可重试样本。
        </p>

        <div className="mb-2 flex items-center gap-2">
          <span className="eyebrow inline-flex items-center gap-1.5">
            <AlertTriangle size={11} strokeWidth={1.9} aria-hidden="true" />
            真实失败 · TRUE FAILURES
          </span>
        </div>
        {summaryQuery.isError && !summary ? (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2.5 text-[11px] leading-relaxed text-danger-ink">
            失败分类摘要不可用：{describeError(summaryQuery.error)}。分类计数保持为空。
            <button
              type="button"
              onClick={() => void summaryQuery.refetch()}
              className="ml-2 underline underline-offset-2"
            >
              {zh.common.retry}
            </button>
          </div>
        ) : summaryQuery.isLoading && !summary ? (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 6 }, (_, index) => (
              <Skeleton key={index} className="h-44 w-full" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
            {TRUE_FAILURE_CLASSES.map((code) => (
              <FailureClusterCard
                key={code}
                cluster={clusterFor(code)}
                canRetry={isOperator}
                selected={filters.failure_class.includes(code)}
                onSelect={() => toggleClass(code)}
                onRetry={() => retryClass(code)}
                retryCount={loadedRetryableFor(code) || undefined}
              />
            ))}
          </div>
        )}

        {!(summaryQuery.isError && !summary) && (
          <div className="mt-4 rounded-[6px] border border-dashed border-line-strong bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] p-2.5">
            <div className="mb-2 flex flex-wrap items-baseline gap-2">
              <span className="eyebrow inline-flex items-center gap-1.5">
                <Ban size={11} strokeWidth={1.9} aria-hidden="true" />
                非失败 · SKIPPED_INVALID_SQL
              </span>
              <span className="text-[10px] text-faint">
                跳过无效 SQL 不属于真实失败，不计入失败率；重试前请确认 SQL 已修正。
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
              {summaryQuery.isLoading && !summary ? (
                <Skeleton className="h-44 w-full" />
              ) : (
                <FailureClusterCard
                  cluster={clusterFor(SKIPPED_CLASS)}
                  canRetry={isOperator}
                  selected={filters.failure_class.includes(SKIPPED_CLASS)}
                  onSelect={() => toggleClass(SKIPPED_CLASS)}
                  onRetry={() => retryClass(SKIPPED_CLASS)}
                  retryCount={loadedRetryableFor(SKIPPED_CLASS) || undefined}
                />
              )}
            </div>
          </div>
        )}

        {summaryQuery.isError && summary && (
          <div className="mt-2 text-[10.5px] text-danger-ink">
            失败分类摘要载入失败：{describeError(summaryQuery.error)}
            <button
              type="button"
              onClick={() => void summaryQuery.refetch()}
              className="ml-2 underline underline-offset-2"
            >
              {zh.common.retry}
            </button>
          </div>
        )}
      </section>

      <div className="mt-4 grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <Card className="min-w-0 self-start overflow-hidden">
          <CardHeader
            eyebrow="ERRORS · NORMALIZED"
            title={zh.failures.topErrors}
            description="服务端折叠数字与 UUID；点击签名后在当前页本地匹配并筛选对应类别。"
            actions={
              <Badge tone="neutral" size="sm">
                {topErrors.length}
              </Badge>
            }
          />
          <CardContent className="px-3 pt-0">
            {summaryQuery.isLoading && !summary ? (
              <div className="space-y-1.5">
                {Array.from({ length: 5 }, (_, index) => (
                  <Skeleton key={index} className="h-10 w-full" />
                ))}
              </div>
            ) : summaryQuery.isError && !summary ? (
              <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] leading-relaxed text-muted">
                失败摘要不可用：{describeError(summaryQuery.error)}
                <button
                  type="button"
                  onClick={() => void summaryQuery.refetch()}
                  className="ml-2 text-accent-ink underline-offset-2 hover:underline"
                >
                  {zh.common.retry}
                </button>
              </div>
            ) : topErrors.length === 0 ? (
              <EmptyState compact title="窗口内无错误签名" description="没有失败消息可归一化。" />
            ) : (
              <ul className="overflow-hidden rounded-[4px] border border-line">
                {topErrors.slice(0, 10).map((error, index) => {
                  const active =
                    signature !== null &&
                    normalizeErrorSignature(signature.message) ===
                      normalizeErrorSignature(error.message);
                  const code = error.class ?? 'UNKNOWN';
                  return (
                    <li key={`${index}-${error.message.slice(0, 24)}`} className="border-b border-line last:border-b-0">
                      <button
                        type="button"
                        onClick={() => applySignature(error)}
                        title={active ? '再次点击清除签名筛选' : error.message}
                        className={cn(
                          'w-full px-2.5 py-2 text-left transition-colors duration-[140ms] hover:bg-[var(--hover-overlay)]',
                          active && 'bg-accent-soft',
                        )}
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone={FAILURE_TONE[code] ?? 'neutral'} size="sm">
                            <span className="mono">{code}</span>
                          </Badge>
                          <span className="tnum ml-auto text-[10px] text-muted">
                            {formatInteger(error.count)}
                          </span>
                          {active && (
                            <span className="mono text-[9px] text-accent-ink">已筛选</span>
                          )}
                        </div>
                        <p
                          className="mono mt-1 line-clamp-2 text-[10px] leading-relaxed text-muted"
                          title={error.message}
                        >
                          {error.message || zh.failureCluster.noMessage}
                        </p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            <p className="mt-2 border-t border-line pt-2 text-[10px] leading-relaxed text-faint">
              签名匹配为客户端近似归一化；服务端全量聚合见本卡片计数。
            </p>
          </CardContent>
        </Card>

        <Card className="min-w-0 overflow-hidden">
          <CardHeader
            eyebrow="FAILURES · TRIAGE"
            title="失败任务"
            description="多选后可执行受控批量重试；重试会删除违规并使 Job 回到 PROCESSING。"
            actions={
              <div className="flex items-center gap-2">
                <Badge tone="neutral" size="sm">
                  {filters.failure_class.length > 0 ? `${filters.failure_class.length} 类` : '全部类别'}
                </Badge>
                <FreshnessBadge freshness={envelope?.freshness ?? null} stale={failuresQuery.isError} />
              </div>
            }
          />

          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-y border-line px-3 py-2">
            <span className="tnum text-[10.5px] text-muted">
              {zh.common.selectedCount(selected.size)}
              <span className="mono ml-1 text-[9.5px] text-faint">/ {MAX_BATCH}</span>
            </span>
            {failuresQuery.isError && envelope && (
              <span className="text-[10px] text-warn-ink">刷新失败 · 显示缓存</span>
            )}
            {selected.size > 0 && (
              <button
                type="button"
                onClick={() => setSelected(new Set())}
                className="text-[10px] text-faint underline-offset-2 hover:text-ink hover:underline"
              >
                {zh.common.clear}
              </button>
            )}
            {signature && (
              <button
                type="button"
                onClick={() => setSignature(null)}
                className="inline-flex items-center gap-1 rounded-[2px] border border-line bg-panel2 px-1.5 py-0.5 text-[10px] text-muted hover:text-ink"
                title="清除错误签名本地筛选"
              >
                <X size={9} strokeWidth={2} />
                错误签名
              </button>
            )}
            <span className="ml-auto hidden items-center gap-1 text-[10px] text-faint md:flex">
              <span className="kbd">j</span>
              <span className="kbd">k</span>
              移动
              <span className="kbd ml-1">x</span>
              勾选
              <span className="kbd ml-1">Shift</span>+<span className="kbd">X</span>
              全选当前页
            </span>
            <Button
              size="sm"
              variant="primary"
              loading={preflightMutation.isPending}
              disabled={!isOperator || !mutationsEnabled || selected.size === 0}
              title={
                !mutationsEnabled
                  ? '写操作已被运维开关禁用'
                  : !isOperator
                    ? '需要 mutate.task 权限'
                    : undefined
              }
              leadingIcon={<RotateCcw size={11} strokeWidth={1.9} />}
              onClick={() => startPreflight([...selected])}
            >
              {zh.failures.preflight}
            </Button>
          </div>

          {!mutationsEnabled ? (
            <div className="border-b border-line bg-warn-soft px-3 py-1.5 text-[10px] leading-relaxed text-warn-ink">
              写操作已被运维开关禁用（MUTATIONS_DISABLED）；仍可查看与预检，但提交会被服务端拒绝。
            </div>
          ) : !isOperator ? (
            <div className="border-b border-line px-3 py-1.5 text-[10px] text-faint">
              仅操作员可执行重试（mutate.task）；当前视图为只读。
            </div>
          ) : null}

          {signature && (
            <div className="border-b border-line bg-[color-mix(in_srgb,var(--warn)_8%,transparent)] px-3 py-1.5 text-[10px] leading-relaxed text-warn-ink">
              本地签名匹配：当前页显示 {formatInteger(visibleItems.length)} / {formatInteger(items.length)} 条。
              翻页后匹配会重新计算；服务端 total 未受此本地筛选影响。
            </div>
          )}

          {failuresQuery.isLoading && !envelope ? (
            <div className="space-y-1 p-3" aria-hidden="true">
              {Array.from({ length: 9 }, (_, index) => (
                <Skeleton key={index} className="h-7 w-full" />
              ))}
            </div>
          ) : failuresQuery.isError && !envelope ? (
            <div className="px-4 py-12 text-center">
              <div className="text-[12.5px] font-medium text-ink">失败列表载入失败</div>
              <div className="mt-1 text-[11px] text-muted">{describeError(failuresQuery.error)}</div>
              <Button
                className="mt-3"
                size="sm"
                variant="secondary"
                onClick={() => void failuresQuery.refetch()}
              >
                {zh.common.retry}
              </Button>
            </div>
          ) : visibleItems.length === 0 ? (
            <EmptyState
              title={signature ? '当前页无该签名任务' : '无匹配失败'}
              description={
                signature
                  ? '签名仅在当前页做本地匹配；翻页或清除签名后查看全部失败。'
                  : '当前筛选没有失败任务。清空筛选或扩大时间窗口后再试。'
              }
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    reset();
                    setSignature(null);
                  }}
                >
                  {zh.common.clearAll}
                </Button>
              }
            />
          ) : (
            <div className="w-full overflow-x-auto">
              <table className="data-table table-fixed" aria-label="失败任务列表">
                <thead>
                  <tr>
                    <th scope="col" className="w-9">
                      <input
                        ref={headerCheckboxRef}
                        type="checkbox"
                        checked={allVisibleSelected}
                        onChange={selectVisible}
                        aria-label="选择当前页"
                        className="size-3.5 cursor-pointer accent-[var(--accent)]"
                      />
                    </th>
                    <th scope="col" className="w-[190px]">任务 / Job</th>
                    <th scope="col" className="w-[164px]">类别</th>
                    <th scope="col">错误</th>
                    <th scope="col" className="w-[140px]">产品 / 用户</th>
                    <th scope="col" className="w-[72px] text-right">尝试</th>
                    <th scope="col" className="w-[78px]">重试</th>
                    <th scope="col" className="w-[120px]">完成时间</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((item, index) => {
                    const code = classCode(item);
                    const checked = selected.has(item.task_id);
                    const active = index === activeIndex;
                    const rawError = item.last_error ?? item.error_message ?? '';
                    return (
                      <tr
                        key={item.task_id}
                        id={`failure-row-${index}`}
                        tabIndex={active ? 0 : -1}
                        aria-selected={active}
                        onFocus={() => setActiveIndex(index)}
                        onClick={(event) => {
                          event.currentTarget.focus();
                          toggleTask(item.task_id);
                        }}
                        className={cn(
                          'cursor-pointer outline-none transition-colors duration-[100ms]',
                          checked && 'bg-accent-soft',
                          active && !checked && 'bg-[var(--hover-overlay)]',
                          active && 'shadow-[inset_2px_0_0_var(--accent)]',
                        )}
                      >
                        <td onClick={(event) => event.stopPropagation()}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleTask(item.task_id)}
                            aria-label={`选择任务 ${item.task_id}`}
                            className="size-3.5 cursor-pointer accent-[var(--accent)]"
                          />
                        </td>
                        <td className="max-w-[190px]">
                          <div className="mono truncate text-[10px] text-ink" title={item.task_id}>
                            {item.task_id}
                          </div>
                          <div className="mono mt-0.5 truncate text-[9.5px] text-faint" title={item.job_id}>
                            {item.job_id}
                          </div>
                          {item.file_name && (
                            <div className="mt-0.5 truncate text-[9.5px] text-faint" title={item.file_name}>
                              {item.file_name}
                            </div>
                          )}
                        </td>
                        <td>
                          <Badge tone={FAILURE_TONE[code] ?? 'neutral'} size="sm">
                            <span className="mono">{code}</span>
                          </Badge>
                          <div className="mt-0.5 text-[9.5px] text-faint">
                            {code === SKIPPED_CLASS ? '非失败 · 跳过' : failureLabel(code)}
                          </div>
                        </td>
                        <td>
                          <div
                            className="line-clamp-2 max-w-[320px] text-[10px] leading-relaxed text-muted"
                            title={rawError}
                          >
                            {rawError || '—'}
                          </div>
                        </td>
                        <td className="max-w-[140px]">
                          <div className="truncate text-[10px] text-muted" title={item.product_name}>
                            {item.product_name || '—'}
                          </div>
                          <div className="mono mt-0.5 flex items-center gap-1 truncate text-[9.5px] text-faint">
                            <span className="truncate">{item.user_id}</span>
                            <span>·</span>
                            <span className="truncate">{item.dialect}</span>
                          </div>
                        </td>
                        <td className="tnum text-right text-[10px]">
                          {formatInteger(item.attempt_count)}
                          <span className="ml-1 text-[9px] text-faint">
                            / r{formatInteger(item.retry_count)}
                          </span>
                        </td>
                        <td>
                          <Badge tone={item.retryable ? 'accent' : 'muted'} size="sm">
                            {item.retryable ? zh.failures.retryable : zh.failures.notRetryable}
                          </Badge>
                        </td>
                        <td className="mono whitespace-nowrap text-[9.5px]">
                          {formatDateTime(item.finished_at, { seconds: false })}
                        </td>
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
      </div>

      <ConfirmActionDialog
        open={dialogOpen && preflight !== null}
        onOpenChange={handleRetryDialogOpenChange}
        title={`重试 ${formatInteger(preflight?.requested ?? 0)} 项失败任务？`}
        description="预检已完成；仅 eligible 任务会被提交，ineligible 会被跳过并逐项列出原因。"
        liveState={retryLiveState}
        consequences={retryConsequences}
        confirmLabel={`提交 ${formatInteger(preflight?.eligible.length ?? 0)} 项重试`}
        typedConfirmation={
          preflight && preflight.requested > 10 ? `RETRY ${preflight.requested}` : null
        }
        isPending={retryMutation.isPending}
        error={
          retryError ?? (retryMutation.error ? describeError(retryMutation.error) : undefined)
        }
        result={retryResultTable}
        operationId={operationId}
        onConfirm={handleRetry}
      >
        {!retryResult && preflight && (
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft px-3 py-2">
              <div className="eyebrow text-ok-ink">可重试 · ELIGIBLE</div>
              <div className="tnum mt-1 text-[20px] font-medium leading-none text-ok-ink">
                {formatInteger(preflight.eligible.length)}
              </div>
              <div className="mt-0.5 text-[9.5px] text-faint">将提交至 /failures/retry</div>
            </div>
            <div
              className={cn(
                'rounded-[4px] border px-3 py-2',
                preflight.ineligible.length > 0
                  ? 'border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft'
                  : 'border-line bg-panel2',
              )}
            >
              <div
                className={cn(
                  'eyebrow',
                  preflight.ineligible.length > 0 && 'text-warn-ink',
                )}
              >
                不可重试 · INELIGIBLE
              </div>
              <div
                className={cn(
                  'tnum mt-1 text-[20px] font-medium leading-none',
                  preflight.ineligible.length > 0 ? 'text-warn-ink' : 'text-muted',
                )}
              >
                {formatInteger(preflight.ineligible.length)}
              </div>
              <div className="mt-0.5 text-[9.5px] text-faint">被跳过；原因见下方</div>
            </div>
          </div>
        )}

        {retryResult && (
          <div className="rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_45%,transparent)] px-3 py-2 text-[10.5px] leading-relaxed text-muted">
            已提交 <span className="tnum text-ink">{formatInteger(retryResult.submitted.length)}</span> ·
            提交失败{' '}
            <span className="tnum text-ink">
              {formatInteger(retryResult.failed_submissions.length)}
            </span>{' '}
            · 耗时 <span className="mono">{formatDurationMs(retryResult.duration_ms)}</span>
            <div className="mono mt-1 truncate text-[9.5px] text-faint">
              operation {retryResult.operation_id}
              {retryResult.audit_id !== null ? ` · audit #${retryResult.audit_id}` : ''}
            </div>
          </div>
        )}

        {!retryResult && preflight && preflight.eligible.length === 0 && (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2 text-[11px] leading-relaxed text-warn-ink">
            预检没有可重试任务；请关闭窗口并调整筛选或时间窗口。
          </div>
        )}

        {!retryResult && preflight && preflight.ineligible.length > 0 && (
          <section>
            <div className="eyebrow mb-1.5">不可重试明细 · INELIGIBLE</div>
            <div className="panel-inset max-h-44 overflow-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">任务</th>
                    <th scope="col">原因</th>
                    <th scope="col">当前状态</th>
                  </tr>
                </thead>
                <tbody>
                  {preflight.ineligible.slice(0, 12).map((item) => (
                    <tr key={item.task_id}>
                      <td className="mono max-w-[170px] truncate text-[9.5px]" title={item.task_id}>
                        {item.task_id}
                      </td>
                      <td className="text-[10px]">{item.reason}</td>
                      <td className="mono text-[9.5px]">{item.current_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {preflight.ineligible.length > 12 && (
              <p className="mt-1 text-[9.5px] text-faint">
                另有 {formatInteger(preflight.ineligible.length - 12)} 项未显示。
              </p>
            )}
          </section>
        )}
      </ConfirmActionDialog>
    </div>
  );
}
