import { useEffect, useMemo, useState, type ReactNode } from 'react';
import {
  Ban,
  ChevronLeft,
  ChevronRight,
  FileSpreadsheet,
  FileText,
  RotateCcw,
} from 'lucide-react';
import {
  downloadJobCsv,
  downloadJobHtml,
  saveDownload,
  useCancelJob,
  useJob,
  useJobStatistics,
  useJobTasks,
  useJobViolations,
  useRetryFailures,
  useRetryPreflight,
} from '@/api/queries';
import { newOperationId } from '@/api/client';
import {
  TASK_STATUSES,
  type RetryPreflightResponse,
  type RetryResult,
  type SeverityCounts,
  type TaskStatus,
  type TimelinePhaseName,
  type ViolationItem,
} from '@/api/types';
import { useAuth } from '@/auth/AuthProvider';
import { Badge, jobStatusTone, taskStatusTone, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { Select } from '@/components/ui/Select';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { SeverityBar } from '@/components/data/SeverityBar';
import { JobTimeline } from '@/components/domain/JobTimeline';
import { RuleHeatmap, type RuleHeatmapRule } from '@/components/domain/RuleHeatmap';
import { InspectorDrawer } from '@/components/overlays/InspectorDrawer';
import {
  ConfirmActionDialog,
  type ConfirmResultTable,
  type ConfirmStateRow,
} from '@/components/overlays/ConfirmActionDialog';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import {
  EMPTY,
  formatAgeSeconds,
  formatDurationMs,
  formatDurationSec,
  formatInteger,
} from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { severityTotal, toSeverityCode } from '@/lib/severity';
import { TaskDrawer } from './TaskDrawer';
import { describeError, ensureDownload } from './shared';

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

function retryWarningText(warning: string): string {
  const known = zh.failures.retryWarnings[warning as keyof typeof zh.failures.retryWarnings];
  return known ?? warning;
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

function severityFromViolations(items: ViolationItem[]): SeverityCounts {
  const counts: SeverityCounts = {
    info: 0,
    minor: 0,
    major: 0,
    blocker: 0,
    critical: 0,
    unknown: 0,
    blocking: 0,
    appealed: 0,
    unmapped: 0,
  };
  for (const item of items) {
    const code = toSeverityCode(item.severity_level);
    counts[code.toLowerCase() as 'info' | 'minor' | 'major' | 'blocker' | 'critical' | 'unknown'] += 1;
    if (code === 'UNKNOWN') counts.unmapped += 1;
    if (item.is_appealed) counts.appealed += 1;
  }
  counts.blocking = counts.blocker + counts.critical;
  return counts;
}

export interface JobDetailDrawerProps {
  jobId: string;
  onClose: () => void;
}

/**
 * URL-driven job inspector (`/jobs/:jobId`). The grid behind it keeps its URL
 * filters; closing restores `/jobs` with the same search string.
 */
export function JobDetailDrawer({ jobId, onClose }: JobDetailDrawerProps) {
  const auth = useAuth();
  const { toast } = useToast();
  const canCancel = auth.hasPermission('mutate.job');
  const canRetryTasks = auth.hasPermission('mutate.task');
  const mutationsEnabled = auth.meta?.mutations_enabled !== false;
  const canReadSql = auth.hasPermission('read.sql_text');

  const jobQuery = useJob(jobId);
  const statsQuery = useJobStatistics(jobId);
  const preflightMutation = useRetryPreflight();
  const retryMutation = useRetryFailures();

  const [includeAppealed, setIncludeAppealed] = useState(true);
  const [taskStatus, setTaskStatus] = useState<'' | TaskStatus>('');
  const [cursorStack, setCursorStack] = useState<Array<string | undefined>>([undefined]);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelOperationId, setCancelOperationId] = useState<string | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<'csv' | 'html' | null>(null);
  const [retryAllRequested, setRetryAllRequested] = useState(false);
  const [retryPreflight, setRetryPreflight] = useState<RetryPreflightResponse | null>(null);
  const [retryDialogOpen, setRetryDialogOpen] = useState(false);
  const [retryOperationId, setRetryOperationId] = useState<string | null>(null);
  const [retryResult, setRetryResult] = useState<RetryResult | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);

  const cancelMutation = useCancelJob();

  // Fetched on demand: one page of FAILURE tasks for the “retry all” workflow.
  const failureTasksQuery = useJobTasks(
    jobId,
    { status: ['FAILURE'], page_size: 100 },
    { enabled: retryAllRequested, staleTime: 0 },
  );

  const violationsQuery = useJobViolations(
    jobId,
    { include_appealed: false, page_size: 100 },
    { enabled: !includeAppealed },
  );

  const cursor = cursorStack[cursorStack.length - 1];
  const tasksQuery = useJobTasks(jobId, {
    status: taskStatus ? [taskStatus] : undefined,
    page_size: 25,
    cursor,
  });

  const detail = jobQuery.data;
  const job = detail?.job;
  const stats = statsQuery.data;
  const taskCounts = job?.tasks;

  useEffect(() => {
    setIncludeAppealed(true);
    setTaskStatus('');
    setCursorStack([undefined]);
    setTaskId(null);
    setCancelOpen(false);
    setCancelError(null);
    cancelMutation.reset();
    setRetryAllRequested(false);
    setRetryPreflight(null);
    setRetryDialogOpen(false);
    setRetryResult(null);
    setRetryError(null);
    preflightMutation.reset();
    retryMutation.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);

  useEffect(() => {
    setCursorStack([undefined]);
  }, [jobId, taskStatus]);

  // “重试全部失败任务”: fetch FAILURE tasks, preflight, then confirm.
  useEffect(() => {
    if (!retryAllRequested) return;
    if (failureTasksQuery.isFetching) return;
    if (failureTasksQuery.isError) {
      setRetryAllRequested(false);
      toast({
        variant: 'error',
        title: '读取失败任务失败',
        description: describeError(failureTasksQuery.error),
      });
      return;
    }
    const data = failureTasksQuery.data;
    if (!data) return;
    setRetryAllRequested(false);

    const ids = [...new Set(data.items.map((task) => task.task_id))].slice(0, 100);
    if (ids.length === 0) {
      toast({
        variant: 'info',
        title: '没有失败任务',
        description: '失败任务可能已被重试或清理，Job 计数已刷新。',
      });
      void jobQuery.refetch();
      return;
    }
    if (data.has_next) {
      toast({
        variant: 'info',
        title: '仅重试前 100 个失败任务',
        description: '失败任务超过单批上限（100）；其余任务可在失败分诊页分批重试。',
      });
    }

    setRetryPreflight(null);
    setRetryResult(null);
    setRetryError(null);
    setRetryDialogOpen(false);
    setRetryOperationId(newOperationId());
    preflightMutation.mutate(
      { task_ids: ids },
      {
        onSuccess: (response) => {
          setRetryPreflight(response);
          setRetryDialogOpen(true);
        },
        onError: (error) =>
          toast({
            variant: 'error',
            title: '重试预检失败',
            description: describeError(error),
          }),
      },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    retryAllRequested,
    failureTasksQuery.isFetching,
    failureTasksQuery.isError,
    failureTasksQuery.data,
    failureTasksQuery.error,
  ]);

  const aggregated = useMemo(
    () => (violationsQuery.data ? severityFromViolations(violationsQuery.data.items) : null),
    [violationsQuery.data],
  );
  const severityCounts: SeverityCounts | null =
    (includeAppealed ? null : aggregated) ?? stats?.severity ?? job?.severity ?? null;
  const appealedTotal = stats?.severity.appealed ?? job?.severity.appealed ?? 0;
  const severityNote = includeAppealed
    ? '服务端聚合包含已申诉违规；关闭开关后按 is_appealed=false 重新聚合。'
    : violationsQuery.data
      ? `已按 is_appealed=false 重新聚合${violationsQuery.data.has_next ? '（仅前 100 条）' : ''}。`
      : violationsQuery.isError
        ? '剔除已申诉的重算失败，暂显示服务端包含已申诉的聚合。'
        : '正在按 is_appealed=false 重算…';

  const taskTotal = taskCounts?.total ?? 0;
  const taskDone = Math.max(
    0,
    taskTotal - (taskCounts?.pending ?? 0) - (taskCounts?.in_progress ?? 0),
  );
  const taskPct = taskTotal > 0 ? Math.min(100, Math.round((taskDone / taskTotal) * 100)) : 0;
  const remaining = (taskCounts?.pending ?? 0) + (taskCounts?.in_progress ?? 0);
  const etaSeconds =
    job && !job.is_terminal && taskDone > 0 && remaining > 0
      ? Math.round(job.created_age_s * (remaining / taskDone))
      : null;
  const etaLabel = !job
    ? EMPTY
    : job.is_terminal
      ? '已终态'
      : job.status === 'ACCEPTED' || job.status === 'EXPANDING'
        ? '等待展开完成'
        : job.finalizing
          ? '等待收尾'
          : etaSeconds !== null
            ? `≈ ${formatDurationSec(etaSeconds)}`
            : remaining > 0
              ? '等待样本'
              : EMPTY;

  const progressSegments = [
    { key: 'success', label: zh.status.task.SUCCESS, value: taskCounts?.success ?? 0, color: 'var(--ok)' },
    { key: 'failure', label: zh.status.task.FAILURE, value: taskCounts?.failure ?? 0, color: 'var(--danger)' },
    {
      key: 'skipped',
      label: zh.failureClass.SKIPPED_INVALID_SQL,
      value: taskCounts?.skipped_invalid ?? 0,
      color: 'var(--sev-unknown)',
    },
    {
      key: 'running',
      label: zh.status.task.IN_PROGRESS,
      value: taskCounts?.in_progress ?? 0,
      color: 'var(--accent)',
    },
    { key: 'pending', label: zh.status.task.PENDING, value: taskCounts?.pending ?? 0, color: 'var(--line-strong)' },
  ];

  const heatRules = useMemo<RuleHeatmapRule[]>(
    () =>
      (stats?.top_rules ?? []).slice(0, 20).map((rule) => ({
        rule_code: rule.rule_code,
        rule_name: rule.rule_name,
        severity_level: rule.severity_level,
        cells: [{ file_name: '全部文件', hits: rule.hits }],
      })),
    [stats],
  );

  const taskItems = tasksQuery.data?.items ?? [];
  const tasksFreshness = tasksQuery.data?.freshness ?? null;

  const changeTaskStatus = (next: '' | TaskStatus) => {
    setTaskStatus(next);
    setCursorStack([undefined]);
  };

  const onPhaseClick = (phase: TimelinePhaseName) => {
    const map: Partial<Record<TimelinePhaseName, TaskStatus>> = {
      ACCEPTED: 'PENDING',
      EXPANDING: 'PENDING',
      PROCESSING: 'IN_PROGRESS',
    };
    setTaskStatus(map[phase] ?? '');
    window.setTimeout(() => {
      document.getElementById('job-tasks-section')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }, 0);
  };

  const runExport = async (kind: 'csv' | 'html') => {
    setExporting(kind);
    try {
      const result = kind === 'csv' ? await downloadJobCsv(jobId) : await downloadJobHtml(jobId);
      await ensureDownload(result);
      const fallback = `job-${jobId}.${kind}`;
      saveDownload(result, fallback);
      toast({
        variant: 'success',
        title: kind === 'csv' ? 'CSV 导出已开始下载' : 'HTML 导出已开始下载',
        description: result.masked
          ? '当前角色无 SQL 文本权限，sql_line 已遮蔽。'
          : (result.filename ?? fallback),
      });
    } catch (error) {
      toast({
        variant: 'error',
        title: zh.errors.EXPORT_GENERATION_FAILED,
        description: describeError(error),
      });
    } finally {
      setExporting(null);
    }
  };

  const openCancel = () => {
    if (!job) return;
    if (!mutationsEnabled) {
      toast({
        variant: 'warning',
        title: '写操作已禁用',
        description: 'OPS_MUTATIONS_ENABLED=false（MUTATIONS_DISABLED）。',
      });
      return;
    }
    if (job.is_terminal || job.cancelled) {
      toast({
        variant: 'warning',
        title: 'Job 已进入终态',
        description: '终态 Job 无法取消；已刷新最新状态。',
      });
      void jobQuery.refetch();
      return;
    }
    setCancelError(null);
    setCancelOperationId(newOperationId());
    cancelMutation.reset();
    setCancelOpen(true);
    void jobQuery.refetch();
  };

  const handleCancel = () => {
    const current = jobQuery.data?.job;
    if (!current) {
      setCancelError('无法读取最新 Job 状态，请刷新后重试。');
      void jobQuery.refetch();
      return;
    }
    if (current.is_terminal || current.cancelled) {
      setCancelError('Job 已进入终态，取消已被拒绝。');
      void jobQuery.refetch();
      return;
    }
    if (!cancelOperationId) {
      setCancelError('缺少 operation_id，请关闭后重试。');
      return;
    }
    setCancelError(null);
    cancelMutation.mutate(
      {
        jobId,
        body: {
          confirm_job_id: jobId,
          expected_status: current.status,
          operation_id: cancelOperationId,
        },
      },
      {
        onSuccess: (result) => {
          setCancelOpen(false);
          toast({
            variant: 'success',
            title: `Job ${jobId} 已取消`,
            description: `已取消 ${formatInteger(result.cancelled_tasks)} 个任务；运行中的 ${formatInteger(result.running_tasks)} 个任务将执行完毕后停止。`,
            action:
              result.audit_id !== null
                ? { label: '查看审计记录', href: `/trust/audit?focus=${result.audit_id}` }
                : undefined,
          });
        },
        onError: (error) => {
          setCancelError(describeError(error));
          void jobQuery.refetch();
        },
      },
    );
  };

  const startRetryAll = () => {
    if (!mutationsEnabled) {
      toast({
        variant: 'warning',
        title: '写操作已禁用',
        description: 'OPS_MUTATIONS_ENABLED=false（MUTATIONS_DISABLED）。',
      });
      return;
    }
    if (!canRetryTasks) {
      toast({
        variant: 'warning',
        title: '权限不足',
        description: '批量重试需要 mutate.task 权限。',
      });
      return;
    }
    setRetryError(null);
    setRetryAllRequested(true);
  };

  const handleRetryAll = () => {
    if (!retryPreflight) return;
    const ids = retryPreflight.eligible.map((item) => item.task_id);
    if (ids.length === 0) {
      setRetryError('预检结果中没有可重试任务。');
      return;
    }
    if (!retryOperationId) {
      setRetryError('缺少 operation_id，请关闭后重试。');
      return;
    }
    setRetryError(null);
    retryMutation.mutate(
      { task_ids: ids, operation_id: retryOperationId, confirm: true },
      {
        onSuccess: (result) => {
          setRetryResult(result);
          const submittedCount = result.submitted.length;
          const failedCount = result.failed_submissions.length;
          toast({
            variant:
              failedCount === 0 ? 'success' : submittedCount === 0 ? 'error' : 'warning',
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
          void jobQuery.refetch();
        },
        onError: (error) => setRetryError(describeError(error)),
      },
    );
  };

  const retryLiveState: ConfirmStateRow[] = retryPreflight
    ? [
        { label: '请求任务', value: formatInteger(retryPreflight.requested), mono: true },
        { label: '可重试', value: formatInteger(retryPreflight.eligible.length), mono: true },
        {
          label: '不可重试',
          value: formatInteger(retryPreflight.ineligible.length),
          mono: true,
          tone: retryPreflight.ineligible.length > 0 ? 'warn' : 'default',
        },
        ...Object.entries(retryPreflight.by_class).map(([code, count]) => ({
          label: `类别 · ${code}`,
          value: formatInteger(count),
          mono: true,
        })),
      ]
    : [];

  const retryConsequences = useMemo(() => {
    const warnings =
      retryPreflight && retryPreflight.warnings.length > 0
        ? retryPreflight.warnings.map((warning) => retryWarningText(String(warning)))
        : [
            '重试将删除这些任务的既有违规记录',
            '所属 Job 状态将回到 PROCESSING',
            '已取消任务将重新执行',
          ];
    return [...warnings, '提交后不可撤销，并写入审计日志。'];
  }, [retryPreflight]);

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

  const cancelLiveState: ConfirmStateRow[] = job
    ? [
        { label: 'Job ID', value: jobId, mono: true },
        {
          label: zh.common.status,
          value: zh.status.job[job.status],
          tone: job.is_terminal ? 'danger' : 'default',
        },
        {
          label: '任务进度',
          value: `${formatInteger(taskDone)} / ${formatInteger(taskTotal)}`,
          mono: true,
        },
        { label: '运行中任务', value: formatInteger(taskCounts?.in_progress), mono: true },
        { label: '待处理任务', value: formatInteger(taskCounts?.pending), mono: true },
        {
          label: '写操作开关',
          value: auth.meta?.mutations_enabled === false ? '已禁用' : '启用',
          tone: auth.meta?.mutations_enabled === false ? 'danger' : 'default',
          mono: true,
        },
        {
          label: '状态截至',
          value: formatDateTime(detail?.freshness.as_of),
          mono: true,
        },
      ]
    : [];

  const cancelable = Boolean(job && !job.is_terminal && !job.cancelled);

  return (
    <>
      <InspectorDrawer
        open
        onClose={onClose}
        eyebrow="FLOW · JOB INSPECTOR"
        title={<span className="mono">{jobId}</span>}
        subtitle={
          job ? (
            <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
              <span className="truncate">{job.product_name || '—'}</span>
              <span aria-hidden="true">·</span>
              <span className="mono">{job.user_id}</span>
              <span aria-hidden="true">·</span>
              <span className="mono">{job.dialect}</span>
            </span>
          ) : (
            '载入 Job…'
          )
        }
        footer={
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="max-w-[24ch] text-[10px] leading-snug text-faint">
              {job
                ? !mutationsEnabled
                  ? '写操作已被运维开关禁用（MUTATIONS_DISABLED）。'
                  : canCancel
                    ? '取消不会中断运行中的任务；未开始的任务将被取消。'
                    : '取消 Job 需要操作员权限（mutate.job）。'
                : '正在读取 Job 状态…'}
            </span>
            {job ? (
              cancelable ? (
                <Button
                  variant="danger"
                  size="sm"
                  disabled={!canCancel || !mutationsEnabled}
                  title={
                    !mutationsEnabled
                      ? '写操作已被运维开关禁用'
                      : !canCancel
                        ? '需要 mutate.job 权限'
                        : undefined
                  }
                  leadingIcon={<Ban size={12} strokeWidth={1.9} />}
                  onClick={openCancel}
                >
                  取消 Job
                </Button>
              ) : (
                <span className="mono text-[10px] text-faint">terminal · 不可取消</span>
              )
            ) : (
              <span className="mono text-[10px] text-faint">—</span>
            )}
          </div>
        }
      >
        {jobQuery.isLoading && !detail ? (
          <div className="space-y-3">
            <SkeletonRows rows={5} />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-32 w-full" />
          </div>
        ) : jobQuery.isError && !detail ? (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2.5 text-[11px] leading-relaxed text-danger-ink">
            {describeError(jobQuery.error)}
            <button
              type="button"
              onClick={() => void jobQuery.refetch()}
              className="ml-2 underline underline-offset-2"
            >
              {zh.common.retry}
            </button>
          </div>
        ) : detail && job ? (
          <div className="space-y-4">
            <DrawerSection
              eyebrow="HEADER"
              title="Job 头信息"
              actions={<FreshnessBadge freshness={detail.freshness} stale={jobQuery.isError} />}
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge tone={jobStatusTone(job.status)} dot={!job.is_terminal} title={job.status}>
                  {zh.status.job[job.status]}
                </Badge>
                {job.finalizing && (
                  <Badge
                    tone="accent"
                    title={`收尾已持续 ${formatDurationSec(job.finalizing_for_s)}`}
                  >
                    收尾中 · {formatDurationSec(job.finalizing_for_s)}
                  </Badge>
                )}
                {job.stuck && (
                  <Badge tone="danger" title={job.stuck.detail}>
                    {stuckLabel(job.stuck.kind)}
                  </Badge>
                )}
                {job.cancelled && <Badge tone="muted">已取消</Badge>}
                {job.failure_class && (
                  <Badge tone={FAILURE_TONE[job.failure_class] ?? 'neutral'}>
                    <span className="mono">{job.failure_class}</span>
                    <span className="ml-1 text-[10px]">{failureLabel(job.failure_class)}</span>
                  </Badge>
                )}
              </div>

              <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-2">
                <Meta label={zh.job.product}>{job.product_name || EMPTY}</Meta>
                <Meta label={zh.job.user} mono>
                  {job.user_id}
                </Meta>
                <Meta label={zh.job.dialect} mono>
                  {job.dialect}
                </Meta>
                <Meta label={zh.job.submissionType} mono>
                  {job.submission_type}
                </Meta>
                <Meta label={zh.job.batch} mono>
                  {job.boc_batch_number ?? EMPTY}
                </Meta>
                <Meta label={zh.job.taskNumber} mono>
                  {job.boc_task_number ?? EMPTY}
                </Meta>
                <Meta label={zh.job.createdAt} mono>
                  {formatDateTime(job.src_created_at)}
                </Meta>
                <Meta label={zh.job.updatedAt} mono>
                  {formatDateTime(job.src_updated_at)}
                </Meta>
                <Meta label="已创建">{formatAgeSeconds(job.created_age_s)}</Meta>
                <Meta label={zh.job.sqlLines}>{formatInteger(job.sql_lines)}</Meta>
                <Meta label={zh.job.rules}>{formatInteger(detail.rules?.length ?? 0)} 条</Meta>
                <Meta label={zh.job.filesWithViolations}>
                  {formatInteger(job.files_with_violations)}
                </Meta>
              </dl>

              <div className="mt-2.5 min-w-0">
                <div className="eyebrow mb-0.5">{zh.job.sourcePath}</div>
                <div className="mono break-all text-[10px] leading-relaxed text-muted">
                  {detail.source_path || EMPTY}
                </div>
              </div>

              {detail.rules && detail.rules.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {detail.rules.map((code) => (
                    <span
                      key={code}
                      className="mono rounded-[2px] border border-line bg-panel2 px-1 py-0.5 text-[9.5px] text-muted"
                    >
                      {code}
                    </span>
                  ))}
                </div>
              )}

              {detail.error_message && (
                <div className="mt-2.5">
                  <div className="eyebrow mb-1">{zh.job.rawError}</div>
                  <pre className="panel-inset mono max-h-32 overflow-auto whitespace-pre-wrap break-words p-2 text-[10.5px] leading-relaxed text-danger-ink">
                    {detail.error_message}
                  </pre>
                </div>
              )}
            </DrawerSection>

            <DrawerSection eyebrow="TIMELINE" title="生命周期">
              <JobTimeline phases={detail.timeline} onPhaseClick={onPhaseClick} />
            </DrawerSection>

            <DrawerSection
              eyebrow="PROGRESS"
              title="进度与 ETA"
              actions={
                (taskCounts?.failure ?? 0) > 0 ? (
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={retryAllRequested || preflightMutation.isPending}
                    disabled={!canRetryTasks || !mutationsEnabled}
                    title={
                      !mutationsEnabled
                        ? '写操作已被运维开关禁用'
                        : !canRetryTasks
                          ? '需要 mutate.task 权限'
                          : '预检后批量重试本 Job 的全部失败任务'
                    }
                    leadingIcon={<RotateCcw size={11} strokeWidth={1.9} />}
                    onClick={startRetryAll}
                  >
                    重试全部失败任务 · {formatInteger(taskCounts?.failure)}
                  </Button>
                ) : null
              }
            >
              <div className="flex items-end justify-between gap-3">
                <div>
                  <div className="tnum text-[24px] font-medium leading-none tracking-[-0.02em] text-ink">
                    {taskPct}%
                  </div>
                  <div className="mt-1 text-[10px] text-faint">
                    {formatInteger(taskDone)} / {formatInteger(taskTotal)} 任务已结束
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-[10px] text-faint">剩余估算</div>
                  <div className="tnum mt-0.5 text-[12px] text-muted">{etaLabel}</div>
                </div>
              </div>

              <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-[var(--track)]" aria-hidden="true">
                {progressSegments.map((segment) => {
                  const width = taskTotal > 0 ? (segment.value / taskTotal) * 100 : 0;
                  if (width <= 0) return null;
                  return (
                    <span
                      key={segment.key}
                      title={`${segment.label} · ${formatInteger(segment.value)}`}
                      style={{ width: `${width}%`, backgroundColor: segment.color }}
                    />
                  );
                })}
              </div>

              <dl className="mt-2 grid grid-cols-3 gap-x-2 gap-y-1.5 text-[10px]">
                <CountRow label={zh.status.task.PENDING} value={taskCounts?.pending} />
                <CountRow label={zh.status.task.IN_PROGRESS} value={taskCounts?.in_progress} />
                <CountRow label={zh.status.task.SUCCESS} value={taskCounts?.success} />
                <CountRow label={zh.status.task.FAILURE} value={taskCounts?.failure} />
                <CountRow label={zh.failureClass.SKIPPED_INVALID_SQL} value={taskCounts?.skipped_invalid} />
                <CountRow label={zh.job.cleanFiles} value={taskCounts?.clean} />
              </dl>

              <p className="mt-2 text-[10px] leading-relaxed text-faint">
                线性估算：服务端 created_age_s × 剩余任务 / 已完成任务；不是承诺 SLA。前端不读取时间戳做差值。
              </p>
            </DrawerSection>

            <DrawerSection
              eyebrow="SEVERITY"
              title="严重级别分布"
              actions={
                <label className="inline-flex items-center gap-1.5 text-[10px] text-muted">
                  <input
                    type="checkbox"
                    checked={includeAppealed}
                    onChange={(event) => setIncludeAppealed(event.target.checked)}
                    className="size-3.5 cursor-pointer accent-[var(--accent)]"
                  />
                  包含已申诉
                  <span className="mono text-[9.5px] text-faint">is_appealed</span>
                </label>
              }
            >
              {severityCounts ? (
                <SeverityBar counts={severityCounts} height={7} legend="full" />
              ) : (
                <SkeletonRows rows={2} />
              )}
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-faint">
                <span>
                  当前视图{' '}
                  <span className="tnum text-muted">{formatInteger(severityTotal(severityCounts))}</span>
                </span>
                <span>
                  全部（含已申诉）{' '}
                  <span className="tnum text-muted">
                    {formatInteger(severityTotal(stats?.severity ?? job.severity))}
                  </span>
                </span>
                <span>
                  blocking{' '}
                  <span className="tnum text-muted">{formatInteger(severityCounts?.blocking)}</span>
                </span>
                <span>
                  {zh.severity.appealed}{' '}
                  <span className="tnum text-muted">{formatInteger(appealedTotal)}</span>
                </span>
                <span>
                  {zh.severity.unmapped}{' '}
                  <span className="tnum text-muted">{formatInteger(severityCounts?.unmapped)}</span>
                </span>
              </div>
              <p className="mt-1.5 text-[10px] leading-relaxed text-faint">{severityNote}</p>
              <p className="mt-0.5 text-[10px] leading-relaxed text-faint">
                {zh.severity.canonicalOrder} · UNKNOWN 以斜线填充。
              </p>
            </DrawerSection>

            <DrawerSection
              eyebrow="RULES"
              title="规则 × 文件热力"
              actions={<FreshnessBadge freshness={stats?.freshness ?? null} stale={statsQuery.isError} />}
            >
              {statsQuery.isLoading && !stats ? (
                <SkeletonRows rows={4} />
              ) : statsQuery.isError && !stats ? (
                <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] text-muted">
                  {describeError(statsQuery.error)}
                </div>
              ) : heatRules.length === 0 ? (
                <EmptyState compact title={zh.heatmap.empty} />
              ) : (
                <>
                  <RuleHeatmap rules={heatRules} files={['全部文件']} maxRules={20} maxFiles={1} />
                  <div className="mt-2 space-y-0.5">
                    {stats?.top_rules.slice(0, 5).map((rule) => (
                      <div
                        key={rule.rule_code}
                        className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5 text-[10px]"
                        title={rule.rule_name ?? rule.rule_code}
                      >
                        <span className="mono text-ink">
                          {rule.rule_code}
                          <span className="ml-1 text-faint">{rule.severity_level ?? 'UNKNOWN'}</span>
                        </span>
                        <span className="tnum text-faint">
                          {formatInteger(rule.hits)} 命中 · {formatInteger(rule.files)} 文件 · 已申诉{' '}
                          {formatInteger(rule.appealed_hits)}
                        </span>
                      </div>
                    ))}
                  </div>
                  <p className="mt-2 text-[10px] leading-relaxed text-faint">
                    接口提供规则级聚合（hits / files）；单元格为规则在全部文件上的命中合计，文件数列用于补充规模。
                  </p>
                </>
              )}
            </DrawerSection>

            <DrawerSection
              id="job-tasks-section"
              eyebrow="TASKS · LIVE"
              title="任务明细"
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    aria-label="任务状态筛选"
                    value={taskStatus}
                    onChange={(event) => changeTaskStatus(event.target.value as '' | TaskStatus)}
                    options={[
                      { value: '', label: '全部状态' },
                      ...TASK_STATUSES.map((status) => ({
                        value: status,
                        label: `${status} · ${zh.status.task[status]}`,
                      })),
                    ]}
                    containerClassName="w-[150px]"
                  />
                  <FreshnessBadge freshness={tasksFreshness} stale={tasksQuery.isError} />
                </div>
              }
            >
              {tasksQuery.isLoading && !tasksQuery.data ? (
                <SkeletonRows rows={6} />
              ) : tasksQuery.isError && !tasksQuery.data ? (
                <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[10.5px] text-muted">
                  {describeError(tasksQuery.error)}
                </div>
              ) : taskItems.length === 0 ? (
                <EmptyState
                  compact
                  title="该筛选无任务"
                  description="切换任务状态，或等待展开阶段写入任务行。"
                />
              ) : (
                <div className="overflow-x-auto rounded-[4px] border border-line">
                  <table className="data-table" aria-label="任务列表">
                    <thead>
                      <tr>
                        <th scope="col">文件 / Task</th>
                        <th scope="col">状态</th>
                        <th scope="col">违规</th>
                        <th scope="col" className="text-right">尝试</th>
                        <th scope="col" className="text-right">排队</th>
                        <th scope="col" className="text-right">处理</th>
                        <th scope="col">Worker</th>
                      </tr>
                    </thead>
                    <tbody>
                      {taskItems.map((task) => (
                        <tr
                          key={task.task_id}
                          onClick={() => setTaskId(task.task_id)}
                          className="cursor-pointer"
                          title={task.task_id}
                        >
                          <td className="max-w-[220px]">
                            <div className="truncate text-[10.5px] text-ink">
                              {task.file_name ?? task.task_id}
                            </div>
                            <div className="mono mt-0.5 truncate text-[9.5px] text-faint">
                              {task.task_id}
                            </div>
                          </td>
                          <td>
                            <Badge tone={taskStatusTone(task.status)} size="sm" title={task.status}>
                              {zh.status.task[task.status]}
                            </Badge>
                          </td>
                          <td className="w-[110px]">
                            {task.severity ? (
                              <>
                                <SeverityBar counts={task.severity} height={3} />
                                <div className="tnum mt-0.5 text-[9.5px] text-faint">
                                  {formatInteger(task.total_violations)}
                                </div>
                              </>
                            ) : (
                              <span className="tnum text-[10px] text-faint">
                                {formatInteger(task.total_violations)}
                              </span>
                            )}
                          </td>
                          <td className="tnum text-right text-[10px]">{formatInteger(task.attempt_count)}</td>
                          <td className="tnum text-right text-[10px]">
                            {formatDurationMs(task.queue_wait_ms)}
                          </td>
                          <td className="tnum text-right text-[10px]">
                            {formatDurationMs(task.processing_ms)}
                          </td>
                          <td className="mono max-w-[110px] truncate text-[9.5px]">
                            {task.worker_id ?? EMPTY}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] text-faint">
                <span className="mono">
                  第 {cursorStack.length} 页 · 本页 {formatInteger(taskItems.length)} 条
                </span>
                <div className="flex items-center gap-1">
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label={zh.pagination.previous}
                    title={zh.pagination.previous}
                    disabled={cursorStack.length <= 1 || tasksQuery.isFetching}
                    onClick={() => setCursorStack((stack) => (stack.length > 1 ? stack.slice(0, -1) : stack))}
                  >
                    <ChevronLeft size={12} strokeWidth={1.9} />
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label={zh.pagination.next}
                    title={zh.pagination.next}
                    disabled={!tasksQuery.data?.has_next || tasksQuery.isFetching}
                    onClick={() =>
                      setCursorStack((stack) => {
                        const next = tasksQuery.data?.next_cursor;
                        return next ? [...stack, next] : stack;
                      })
                    }
                  >
                    <ChevronRight size={12} strokeWidth={1.9} />
                  </Button>
                </div>
              </div>
              <p className="mt-1 text-[10px] text-faint">
                任务行由 T0 实时轮询；排队等待与处理耗时为服务端字段。
              </p>
            </DrawerSection>

            <DrawerSection
              eyebrow="EXPORTS"
              title="导出"
              actions={<span className="mono text-[9.5px] text-faint">attachment</span>}
            >
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  loading={exporting === 'csv'}
                  leadingIcon={<FileSpreadsheet size={12} strokeWidth={1.9} />}
                  onClick={() => void runExport('csv')}
                >
                  CSV（规范列）
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  loading={exporting === 'html'}
                  disabled={!canReadSql}
                  title={!canReadSql ? '需要 read.sql_text 权限' : undefined}
                  leadingIcon={<FileText size={12} strokeWidth={1.9} />}
                  onClick={() => void runExport('html')}
                >
                  HTML（沙箱附件）
                </Button>
              </div>
              <p className="mt-2 text-[10px] leading-relaxed text-faint">
                CSV 使用规范列、UTF-8 BOM；viewer 的 sql_line 为空。HTML 始终以附件下载；若上游返回 200 JSON
                错误，这里会显示解析后的错误消息而不是保存伪文件。
              </p>
            </DrawerSection>
          </div>
        ) : (
          <EmptyState compact title="Job 不存在" description="该 job_id 不在源库中，或已被清理。" />
        )}
      </InspectorDrawer>

      {taskId && (
        <TaskDrawer key={taskId} taskId={taskId} jobId={jobId} onClose={() => setTaskId(null)} />
      )}

      <ConfirmActionDialog
        open={cancelOpen}
        onOpenChange={(open) => {
          setCancelOpen(open);
          if (!open) setCancelError(null);
        }}
        title={`取消 Job ${jobId}？`}
        description="服务端会重新读取 T0 状态；若状态已变化，将以 409 CONFLICT_STATE_CHANGED 拒绝本次取消。"
        liveState={cancelLiveState}
        consequences={[
          '运行中的任务不会被中断，将执行完毕后停止。',
          '尚未开始的任务将被取消。',
          '取消操作写入审计日志，不可撤销。',
        ]}
        confirmLabel="确认取消 Job"
        destructive
        typedConfirmation={jobId}
        isPending={cancelMutation.isPending}
        error={
          cancelError ??
          (cancelMutation.error ? describeError(cancelMutation.error) : undefined)
        }
        operationId={cancelOperationId}
        onConfirm={handleCancel}
      />

      <ConfirmActionDialog
        open={retryDialogOpen && retryPreflight !== null}
        onOpenChange={(open) => {
          setRetryDialogOpen(open);
          if (!open) {
            setRetryError(null);
            if (retryResult) {
              setRetryPreflight(null);
              setRetryResult(null);
            }
          }
        }}
        title={`重试 ${formatInteger(retryPreflight?.requested ?? 0)} 个失败任务？`}
        description="预检已完成；仅 eligible 任务会被提交，ineligible 会被跳过并逐项列出原因。"
        liveState={retryLiveState}
        consequences={retryConsequences}
        confirmLabel={`提交 ${formatInteger(retryPreflight?.eligible.length ?? 0)} 项重试`}
        typedConfirmation={
          retryPreflight && retryPreflight.requested > 10
            ? `RETRY ${retryPreflight.requested}`
            : null
        }
        isPending={retryMutation.isPending}
        error={
          retryError ??
          (retryMutation.error ? describeError(retryMutation.error) : undefined)
        }
        result={retryResultTable}
        operationId={retryOperationId}
        onConfirm={handleRetryAll}
      >
        {!retryResult && retryPreflight && (
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft px-3 py-2">
              <div className="eyebrow text-ok-ink">可重试 · ELIGIBLE</div>
              <div className="tnum mt-1 text-[20px] font-medium leading-none text-ok-ink">
                {formatInteger(retryPreflight.eligible.length)}
              </div>
              <div className="mt-0.5 text-[9.5px] text-faint">将提交至 /failures/retry</div>
            </div>
            <div
              className={cn(
                'rounded-[4px] border px-3 py-2',
                retryPreflight.ineligible.length > 0
                  ? 'border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft'
                  : 'border-line bg-panel2',
              )}
            >
              <div
                className={cn(
                  'eyebrow',
                  retryPreflight.ineligible.length > 0 && 'text-warn-ink',
                )}
              >
                不可重试 · INELIGIBLE
              </div>
              <div
                className={cn(
                  'tnum mt-1 text-[20px] font-medium leading-none',
                  retryPreflight.ineligible.length > 0 ? 'text-warn-ink' : 'text-muted',
                )}
              >
                {formatInteger(retryPreflight.ineligible.length)}
              </div>
              <div className="mt-0.5 text-[9.5px] text-faint">被跳过；原因见下方</div>
            </div>
          </div>
        )}

        {!retryResult && retryPreflight && retryPreflight.eligible.length === 0 && (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2 text-[11px] leading-relaxed text-warn-ink">
            预检没有可重试任务；请关闭窗口并刷新 Job 状态。
          </div>
        )}

        {!retryResult && retryPreflight && retryPreflight.ineligible.length > 0 && (
          <section>
            <div className="eyebrow mb-1.5">不可重试明细 · INELIGIBLE</div>
            <div className="panel-inset max-h-40 overflow-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">任务</th>
                    <th scope="col">原因</th>
                    <th scope="col">当前状态</th>
                  </tr>
                </thead>
                <tbody>
                  {retryPreflight.ineligible.slice(0, 10).map((item) => (
                    <tr key={item.task_id}>
                      <td
                        className="mono max-w-[170px] truncate text-[9.5px]"
                        title={item.task_id}
                      >
                        {item.task_id}
                      </td>
                      <td className="text-[10px]">{item.reason}</td>
                      <td className="mono text-[9.5px]">{item.current_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {retryPreflight.ineligible.length > 10 && (
              <p className="mt-1 text-[9.5px] text-faint">
                另有 {formatInteger(retryPreflight.ineligible.length - 10)} 项未显示。
              </p>
            )}
          </section>
        )}
      </ConfirmActionDialog>
    </>
  );
}

function DrawerSection({
  id,
  eyebrow,
  title,
  actions,
  children,
}: {
  id?: string;
  eyebrow: string;
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="border-b border-line pb-4 last:border-b-0">
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="eyebrow">{eyebrow}</div>
          <h3 className="mt-0.5 text-[12px] font-semibold leading-tight text-ink">{title}</h3>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

function Meta({
  label,
  children,
  mono = false,
}: {
  label: string;
  children: ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="min-w-0">
      <dt className="text-[10px] text-faint">{label}</dt>
      <dd className={cn('mt-0.5 truncate text-[11px] text-muted', mono && 'mono text-[10.5px]')}>
        {children}
      </dd>
    </div>
  );
}

function CountRow({ label, value }: { label: string; value: number | undefined }) {
  return (
    <div className="flex items-baseline justify-between gap-1">
      <dt className="truncate text-faint" title={label}>
        {label}
      </dt>
      <dd className="tnum text-muted">{formatInteger(value)}</dd>
    </div>
  );
}
