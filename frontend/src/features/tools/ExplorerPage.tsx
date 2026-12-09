import { useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Bookmark,
  BookmarkPlus,
  CheckCircle2,
  Code2,
  Download,
  Eraser,
  History,
  ListFilter,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Table2,
  Terminal,
  Trash2,
} from 'lucide-react';
import {
  downloadExplorerSqlCsv,
  downloadExplorerTasksCsv,
  downloadExplorerViolationsCsv,
  useCreateSavedQuery,
  useDeleteSavedQuery,
  useExplorerTasks,
  useExplorerViolations,
  useQueryHistory,
  useRunSql,
  useSavedQueries,
  useSqlTemplates,
  type ExplorerQueryHistoryStatus,
  type ExplorerSqlTemplate,
  type ExplorerSqlValue,
  type ExplorerTaskRow,
  type ExplorerTaskSort,
  type ExplorerTasksQuery,
  type ExplorerViolationRow,
  type ExplorerViolationsQuery,
  type SavedQuery,
} from '@/api/explorerApi';
import { OpsApiError } from '@/api/client';
import {
  FAILURE_CLASSES,
  TASK_STATUSES,
  type TaskStatus,
} from '@/api/types';
import { saveDownload } from '@/api/queries';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { copyText } from '@/lib/clipboard';
import { formatInteger } from '@/lib/format';
import { useDebouncedValue } from '@/lib/hooks';
import { SEVERITY_ORDER, severityLabel } from '@/lib/severity';
import { formatDateTime } from '@/lib/time';
import { Badge, taskStatusTone, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Pagination } from '@/components/data/Pagination';
import { MaskedField } from '@/components/data/MaskedField';
import { SeverityBar } from '@/components/data/SeverityBar';
import { Select } from '@/components/ui/Select';
import { SkeletonRows } from '@/components/ui/Skeleton';
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui/Tabs';
import { useToast } from '@/components/ui/Toast';
import {
  Segmented,
  ToggleChip,
  describeError,
  ensureDownload,
  type SegmentedOption,
} from '@/features/flow/shared';

/* ------------------------------------------------------------------ */
/* Constants and helpers                                               */
/* ------------------------------------------------------------------ */

const READONLY_MAX_ROWS = 500;
const SQL_EXPORT_MAX_ROWS = 5_000;
const EXPLORER_WINDOW_DAYS = { '7d': 7, '14d': 14, '30d': 30 } as const;
type ExplorerWindow = keyof typeof EXPLORER_WINDOW_DAYS;

const WINDOW_ITEMS: ReadonlyArray<SegmentedOption<ExplorerWindow>> = [
  { value: '7d', label: '7d', title: '最近 7 天' },
  { value: '14d', label: '14d', title: '最近 14 天' },
  { value: '30d', label: '30d', title: '最近 30 天' },
];

const TASK_STATUS_OPTIONS = TASK_STATUSES.map((status) => ({
  value: status,
  label: `${status} · ${zh.status.task[status]}`,
}));

const FAILURE_CLASS_OPTIONS = FAILURE_CLASSES.map((code) => ({
  value: code,
  label: `${code} · ${zh.failureClass[code]}`,
}));

const SEVERITY_OPTIONS = SEVERITY_ORDER.map((code) => ({
  value: code,
  label: `${code} · ${severityLabel(code)}`,
}));

const SORT_OPTIONS: Array<{ value: ExplorerTaskSort; label: string }> = [
  { value: 'updated_at', label: '更新时间' },
  { value: 'created_at', label: '创建时间' },
  { value: 'violations', label: '违规总数' },
  { value: 'blocking', label: '阻断级违规' },
  { value: 'sql_lines', label: 'SQL 行数' },
  { value: 'file_name', label: '文件名' },
  { value: 'task_id', label: 'Task ID' },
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

const HISTORY_STATUS_META: Record<
  ExplorerQueryHistoryStatus,
  { label: string; tone: BadgeTone }
> = {
  success: { label: '成功', tone: 'ok' },
  error: { label: '失败', tone: 'danger' },
  blocked: { label: '被阻止', tone: 'warn' },
};

function taskStatusLabel(status: string): string {
  return (zh.status.task as Record<string, string>)[status] ?? status;
}

function jobStatusLabel(status: string | null | undefined): string {
  if (!status) return '—';
  return (zh.status.job as Record<string, string>)[status] ?? status;
}

function failureClassLabel(code: string | null | undefined): string {
  if (!code) return '—';
  return (zh.failureClass as Record<string, string>)[code] ?? code;
}

function isTruthy(value: boolean | number | null | undefined): boolean {
  return Boolean(value);
}

function reasonOf(error: OpsApiError): string | null {
  const reason = error.details?.reason;
  return typeof reason === 'string' && reason.trim() ? reason : null;
}

/** Server messages are already operator-facing Chinese; prefer them over code copy. */
function describeFailure(error: unknown): string {
  if (error instanceof OpsApiError) return error.message || describeError(error);
  return describeError(error);
}

/* ------------------------------------------------------------------ */
/* Filter state                                                        */
/* ------------------------------------------------------------------ */

interface TaskFilters {
  q: string;
  status: string;
  failure_class: string;
  product_name: string;
  user_id: string;
  dialect: string;
  boc_batch_number: string;
  min_violations: string;
  only_blocking: boolean;
  window: ExplorerWindow;
  sort: ExplorerTaskSort;
  order: 'asc' | 'desc';
  page: number;
  page_size: number;
}

const DEFAULT_TASK_FILTERS: TaskFilters = {
  q: '',
  status: '',
  failure_class: '',
  product_name: '',
  user_id: '',
  dialect: '',
  boc_batch_number: '',
  min_violations: '',
  only_blocking: false,
  window: '7d',
  sort: 'updated_at',
  order: 'desc',
  page: 1,
  page_size: 50,
};

interface ViolationFilters {
  rule_code: string;
  severity_level: string;
  job_id: string;
  text: string;
  include_appealed: boolean;
  window: ExplorerWindow;
  page: number;
  page_size: number;
}

const DEFAULT_VIOLATION_FILTERS: ViolationFilters = {
  rule_code: '',
  severity_level: '',
  job_id: '',
  text: '',
  include_appealed: false,
  window: '7d',
  page: 1,
  page_size: 50,
};

/* ------------------------------------------------------------------ */
/* Small presentational pieces                                         */
/* ------------------------------------------------------------------ */

function FilterSurface({
  children,
  actions,
  note,
}: {
  children: ReactNode;
  actions?: ReactNode;
  note?: ReactNode;
}) {
  return (
    <Card className="px-3 py-2.5">
      <div className="flex flex-wrap items-end gap-x-2 gap-y-2">
        {children}
        {actions && (
          <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div>
        )}
      </div>
      {note && (
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-line pt-2 text-[10px] leading-relaxed text-faint">
          {note}
        </div>
      )}
    </Card>
  );
}

function JobLink({ jobId }: { jobId: string }) {
  return (
    <Link
      to={`/jobs/${encodeURIComponent(jobId)}`}
      title={`打开 Job ${jobId}`}
      className="link-accent mono text-[11px]"
    >
      {jobId}
    </Link>
  );
}

function TaskStatusPill({ status }: { status: string }) {
  const known = (TASK_STATUSES as readonly string[]).includes(status);
  const tone = known ? taskStatusTone(status as TaskStatus) : 'neutral';
  return (
    <Badge
      tone={tone}
      size="sm"
      dot={status === 'IN_PROGRESS'}
      title={status}
    >
      {taskStatusLabel(status)}
    </Badge>
  );
}

function FailureBadge({ code }: { code: string | null }) {
  if (!code) return <span className="text-[10px] text-faint">—</span>;
  return (
    <Badge tone={FAILURE_TONE[code] ?? 'neutral'} size="sm" title={code}>
      {failureClassLabel(code)}
    </Badge>
  );
}

function HistoryStatusBadge({ status }: { status: ExplorerQueryHistoryStatus }) {
  const meta = HISTORY_STATUS_META[status] ?? { label: status, tone: 'neutral' as BadgeTone };
  return (
    <Badge tone={meta.tone} size="sm" title={status}>
      {meta.label}
    </Badge>
  );
}

function TaskErrorCell({ task }: { task: ExplorerTaskRow }) {
  const message = task.error_message ?? task.last_error ?? task.job_error_message;
  if (!message) return <span className="text-[10px] text-faint">—</span>;
  return (
    <span className="inline-flex max-w-[230px] items-start gap-1.5" title={message}>
      <AlertTriangle
        size={10}
        strokeWidth={2}
        aria-hidden="true"
        className="mt-0.5 shrink-0 text-danger-ink"
      />
      <span className="truncate text-[10.5px] leading-relaxed text-muted">{message}</span>
    </span>
  );
}

function CopyableCell({
  column,
  value,
  onCopy,
}: {
  column: string;
  value: ExplorerSqlValue;
  onCopy: (column: string, value: ExplorerSqlValue) => void;
}) {
  if (value === null || value === undefined) {
    return (
      <td className="p-0">
        <button
          type="button"
          onClick={() => onCopy(column, value)}
          title={`${column} = NULL`}
          className="block w-full px-2.5 py-[7px] text-left"
        >
          <Badge tone="muted" size="sm" mono>
            NULL
          </Badge>
        </button>
      </td>
    );
  }

  const text = typeof value === 'string' ? value : String(value);
  const compact = text.replace(/\s+/g, ' ').trim();
  const display = compact.length > 96 ? `${compact.slice(0, 96)}…` : compact || '""';
  return (
    <td className="max-w-[340px] p-0">
      <button
        type="button"
        onClick={() => onCopy(column, value)}
        title={text.includes('\n') || text.length > 96 ? text : `点击复制 ${column}`}
        className="mono block w-full max-w-[340px] truncate px-2.5 py-[7px] text-left text-[11px] text-muted transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
      >
        {display}
      </button>
    </td>
  );
}

function InlineError({
  title,
  error,
  onRetry,
}: {
  title: string;
  error: unknown;
  onRetry: () => void;
}) {
  return (
    <div className="p-4">
      <div
        role="alert"
        className="rounded-[5px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-3.5 py-3"
      >
        <div className="flex items-start gap-2.5">
          <AlertTriangle
            size={15}
            strokeWidth={1.9}
            aria-hidden="true"
            className="mt-0.5 shrink-0 text-danger-ink"
          />
          <div className="min-w-0">
            <div className="text-[12.5px] font-medium text-danger-ink">{title}</div>
            <p className="mt-1 break-words text-[11px] leading-relaxed text-muted">
              {describeFailure(error)}
            </p>
            <Button variant="secondary" size="sm" className="mt-3" onClick={onRetry}>
              重试
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function ConsoleErrorAlert({
  error,
  onRetry,
}: {
  error: OpsApiError;
  onRetry: () => void;
}) {
  const reason = reasonOf(error);
  const blocked = error.code === 'VALIDATION_ERROR';
  const timeout = error.code === 'SOURCE_TIMEOUT';
  const degraded = error.code === 'DEGRADED_READ_MODEL_ONLY';
  const budget = error.code === 'SOURCE_BUDGET_EXCEEDED';

  let title = '查询执行失败';
  let hint = '请检查 SQL 语法、表名与列名；单条语句最多运行 5 秒。';
  if (blocked) {
    title = '只读守卫已阻止该语句';
    if (reason === 'STATEMENT_TOO_LONG') {
      hint = 'SQL 长度超过 100,000 字符上限，请精简后重试。';
    } else if (reason === 'MULTI_STATEMENT') {
      hint = '一次仅允许执行一条只读语句；请移除分号后的第二条语句。';
    } else if (reason === 'EXECUTABLE_COMMENT') {
      hint = '检测到 MySQL 可执行注释（/*!），只读守卫已拒绝该语句。';
    } else if (reason === 'NUL_BYTE') {
      hint = 'SQL 中包含空字节（NUL），请清理后重试。';
    } else {
      hint = '仅允许单条 SELECT / WITH / SHOW / EXPLAIN；请移除写操作、DDL 或多语句后重试。';
    }
  } else if (timeout) {
    title = '查询超时（5 秒）';
    hint = '请缩小时间范围、增加过滤条件或 LIMIT 后重试。';
  } else if (degraded) {
    title = '数据源不可用';
    hint = '请前往「数据源管理」检查连接，或稍后重试。';
  } else if (budget) {
    title = '查询预算已超限';
    hint = '请稍后重试，或缩小查询范围。';
  }

  const warnTone = blocked || timeout || budget;
  return (
    <div className="p-4">
      <div
        role="alert"
        className={cn(
          'rounded-[5px] border px-3.5 py-3',
          warnTone
            ? 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft'
            : 'border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft',
        )}
      >
        <div className="flex items-start gap-2.5">
          <AlertTriangle
            size={15}
            strokeWidth={1.9}
            aria-hidden="true"
            className={cn(
              'mt-0.5 shrink-0',
              warnTone ? 'text-warn-ink' : 'text-danger-ink',
            )}
          />
          <div className="min-w-0 flex-1">
            <div
              className={cn(
                'text-[12.5px] font-medium',
                warnTone ? 'text-warn-ink' : 'text-danger-ink',
              )}
            >
              {title}
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-muted">{hint}</p>
            {reason && (
              <div className="panel-inset mono mt-2 max-h-[140px] overflow-auto whitespace-pre-wrap break-words p-2 text-[10.5px] leading-relaxed text-muted">
                {reason}
              </div>
            )}
            <div className="mt-2 flex flex-wrap items-center gap-2 text-[9.5px] text-faint">
              <span className="mono rounded-[2px] bg-[color-mix(in_srgb,var(--panel-2)_70%,transparent)] px-1.5 py-0.5">
                {error.code}
              </span>
              {error.requestId && (
                <span className="mono truncate" title={error.requestId}>
                  请求 ID {error.requestId}
                </span>
              )}
            </div>
            <Button variant="secondary" size="sm" className="mt-3" onClick={onRetry}>
              重试
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                               */
/* ------------------------------------------------------------------ */

type ExplorerTab = 'console' | 'tasks' | 'violations';
type SidebarTab = 'templates' | 'saved' | 'history';

export default function ExplorerPage() {
  const { toast } = useToast();
  const [tab, setTab] = useState<ExplorerTab>('console');

  /* -- console ----------------------------------------------------- */
  const [sql, setSql] = useState('');
  const [resultFilter, setResultFilter] = useState('');
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>('templates');
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState('');
  const [saveCategory, setSaveCategory] = useState('自定义');
  const [saveDescription, setSaveDescription] = useState('');
  const [saveNameError, setSaveNameError] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SavedQuery | null>(null);
  const [exportingSql, setExportingSql] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const saveTitleId = useId();
  const saveDescId = useId();
  const categoryListId = useId();
  const deleteTitleId = useId();

  const templatesQuery = useSqlTemplates();
  const savedQueriesQuery = useSavedQueries();
  const historyQuery = useQueryHistory({ page: 1, page_size: 30 });
  const runSql = useRunSql();
  const createSaved = useCreateSavedQuery();
  const deleteSaved = useDeleteSavedQuery();

  const templates = templatesQuery.data?.items ?? [];
  const savedQueries = savedQueriesQuery.data?.items ?? [];
  const historyItems = historyQuery.data?.items ?? [];
  const dialect = templatesQuery.data?.dialect ?? '—';

  const templateGroups = useMemo(() => {
    const groups = new Map<string, ExplorerSqlTemplate[]>();
    for (const template of templates) {
      const bucket = groups.get(template.category);
      if (bucket) bucket.push(template);
      else groups.set(template.category, [template]);
    }
    return Array.from(groups.entries());
  }, [templates]);

  const categoryOptions = useMemo(() => {
    const values = new Set<string>(['自定义']);
    for (const template of templates) values.add(template.category);
    for (const query of savedQueries) if (query.category) values.add(query.category);
    return Array.from(values);
  }, [templates, savedQueries]);

  const resultRows = runSql.data?.rows ?? [];
  const resultColumns = runSql.data?.columns ?? [];
  const filteredResultRows = useMemo(() => {
    const needle = resultFilter.trim().toLowerCase();
    if (!needle) return resultRows;
    return resultRows.filter((row) =>
      resultColumns.some((column) => {
        const value = row[column];
        return value !== null && value !== undefined
          ? String(value).toLowerCase().includes(needle)
          : false;
      }),
    );
  }, [resultRows, resultColumns, resultFilter]);

  const sqlLineCount = sql.length === 0 ? 0 : sql.split(/\r?\n/).length;

  /* -- cross-job task search --------------------------------------- */
  const [taskFilters, setTaskFilters] = useState<TaskFilters>({
    ...DEFAULT_TASK_FILTERS,
  });
  const debouncedTaskQ = useDebouncedValue(taskFilters.q, 300);
  const debouncedTaskProduct = useDebouncedValue(taskFilters.product_name, 300);
  const debouncedTaskUser = useDebouncedValue(taskFilters.user_id, 300);
  const debouncedTaskDialect = useDebouncedValue(taskFilters.dialect, 300);
  const debouncedTaskBatch = useDebouncedValue(taskFilters.boc_batch_number, 300);

  const taskParams = useMemo<ExplorerTasksQuery>(() => {
    const minViolations = Number.parseInt(taskFilters.min_violations, 10);
    return {
      q: debouncedTaskQ.trim() || undefined,
      status: taskFilters.status || undefined,
      failure_class: taskFilters.failure_class || undefined,
      product_name: debouncedTaskProduct.trim() || undefined,
      user_id: debouncedTaskUser.trim() || undefined,
      dialect: debouncedTaskDialect.trim() || undefined,
      boc_batch_number: debouncedTaskBatch.trim() || undefined,
      min_violations:
        Number.isFinite(minViolations) && minViolations > 0 ? minViolations : undefined,
      only_blocking: taskFilters.only_blocking || undefined,
      window_days: EXPLORER_WINDOW_DAYS[taskFilters.window],
      sort: taskFilters.sort,
      order: taskFilters.order,
      page: taskFilters.page,
      page_size: taskFilters.page_size,
    };
  }, [
    debouncedTaskQ,
    debouncedTaskProduct,
    debouncedTaskUser,
    debouncedTaskDialect,
    debouncedTaskBatch,
    taskFilters.status,
    taskFilters.failure_class,
    taskFilters.min_violations,
    taskFilters.only_blocking,
    taskFilters.window,
    taskFilters.sort,
    taskFilters.order,
    taskFilters.page,
    taskFilters.page_size,
  ]);

  const tasksQuery = useExplorerTasks(taskParams, { enabled: tab === 'tasks' });
  const tasks = tasksQuery.data?.items ?? [];
  const [exportingTasks, setExportingTasks] = useState(false);

  const patchTask = (patch: Partial<TaskFilters>) => {
    setTaskFilters((previous) => ({
      ...previous,
      ...patch,
      page: patch.page ?? 1,
    }));
  };

  const resetTasks = () => setTaskFilters({ ...DEFAULT_TASK_FILTERS });

  /* -- cross-job violation search ---------------------------------- */
  const [violationFilters, setViolationFilters] = useState<ViolationFilters>({
    ...DEFAULT_VIOLATION_FILTERS,
  });
  const debouncedRuleCode = useDebouncedValue(violationFilters.rule_code, 300);
  const debouncedViolationText = useDebouncedValue(violationFilters.text, 300);
  const debouncedJobFilter = useDebouncedValue(violationFilters.job_id, 300);

  const violationParams = useMemo<ExplorerViolationsQuery>(
    () => ({
      rule_code: debouncedRuleCode.trim() || undefined,
      severity_level: violationFilters.severity_level || undefined,
      include_appealed: violationFilters.include_appealed || undefined,
      q: debouncedViolationText.trim() || undefined,
      window_days: EXPLORER_WINDOW_DAYS[violationFilters.window],
      page: violationFilters.page,
      page_size: violationFilters.page_size,
    }),
    [
      debouncedRuleCode,
      debouncedViolationText,
      violationFilters.severity_level,
      violationFilters.include_appealed,
      violationFilters.window,
      violationFilters.page,
      violationFilters.page_size,
    ],
  );

  const violationsQuery = useExplorerViolations(violationParams, {
    enabled: tab === 'violations',
  });
  const violationRows = violationsQuery.data?.items ?? [];
  const violationMasked = violationsQuery.data?.masked === true;
  const jobFilterNeedle = debouncedJobFilter.trim().toLowerCase();
  const visibleViolations = useMemo(() => {
    if (!jobFilterNeedle) return violationRows;
    return violationRows.filter((row) =>
      row.job_id.toLowerCase().includes(jobFilterNeedle),
    );
  }, [violationRows, jobFilterNeedle]);
  const [exportingViolations, setExportingViolations] = useState(false);

  const patchViolation = (patch: Partial<ViolationFilters>) => {
    setViolationFilters((previous) => ({
      ...previous,
      ...patch,
      page: patch.page ?? 1,
    }));
  };

  const resetViolations = () =>
    setViolationFilters({ ...DEFAULT_VIOLATION_FILTERS });

  /* -- console actions --------------------------------------------- */
  const execute = (override?: string) => {
    if (runSql.isPending) return;
    const statement = (override ?? sql).trim();
    if (!statement) {
      toast({ title: '请输入 SQL 后再运行。', variant: 'warning' });
      return;
    }
    if (override !== undefined) setSql(override);
    setResultFilter('');
    runSql.mutate({ sql: statement, max_rows: READONLY_MAX_ROWS });
    textareaRef.current?.focus();
  };

  const loadTemplate = (template: ExplorerSqlTemplate, run: boolean) => {
    setSql(template.sql);
    setResultFilter('');
    textareaRef.current?.focus();
    if (run) {
      execute(template.sql);
    } else {
      toast({
        variant: 'info',
        title: `已载入模板「${template.title}」`,
        description: template.category,
      });
    }
  };

  const restoreHistory = (item: { sql_text: string | null }) => {
    if (!item.sql_text) {
      toast({
        variant: 'warning',
        title: '无法恢复该历史查询',
        description: '当前角色缺少 read.sql_text 权限，服务端已遮蔽 SQL 文本。',
      });
      return;
    }
    setSql(item.sql_text);
    setResultFilter('');
    textareaRef.current?.focus();
    toast({ variant: 'info', title: '已恢复历史查询到编辑器' });
  };

  const loadSavedQuery = (query: SavedQuery) => {
    setSql(query.sql_text);
    setResultFilter('');
    textareaRef.current?.focus();
    toast({
      variant: 'info',
      title: `已载入收藏「${query.name}」`,
      description: query.category || '自定义',
    });
  };

  const clearConsole = () => {
    setSql('');
    setResultFilter('');
    runSql.reset();
    setSaveOpen(false);
    textareaRef.current?.focus();
    toast({ variant: 'info', title: '已清空编辑器与结果' });
  };

  const refreshSidebar = () => {
    void templatesQuery.refetch();
    void savedQueriesQuery.refetch();
    void historyQuery.refetch();
  };

  const copyCell = async (column: string, value: ExplorerSqlValue) => {
    if (value === null || value === undefined) {
      toast({
        variant: 'info',
        title: '该单元格为 NULL',
        description: `${column} 没有可复制的内容。`,
        durationMs: 2_400,
      });
      return;
    }
    const text = typeof value === 'string' ? value : String(value);
    const ok = await copyText(text);
    if (!ok) {
      toast({ variant: 'error', title: zh.toast.copyFailed });
      return;
    }
    toast({
      variant: 'success',
      title: `${column} 已复制`,
      description: text.length > 120 ? `${text.slice(0, 120)}…` : text || '（空字符串）',
      durationMs: 2_200,
    });
  };

  const exportSql = async () => {
    if (!sql.trim()) {
      toast({ variant: 'warning', title: '请输入 SQL 后再导出。' });
      return;
    }
    setExportingSql(true);
    try {
      const result = await downloadExplorerSqlCsv(sql.trim());
      await ensureDownload(result);
      // All explorer CSV endpoints share `filename="explorer.csv"`; use a
      // semantic name so the three exports stay distinguishable on disk.
      saveDownload({ ...result, filename: null }, 'explorer-query.csv');
      toast({
        variant: result.masked ? 'warning' : 'success',
        title: 'CSV 导出已开始下载',
        description: result.masked
          ? '服务端已按权限遮蔽 SQL 文本列；最多导出 5,000 行。'
          : '只读查询结果，最多导出 5,000 行。',
      });
    } catch (error) {
      toast({ variant: 'error', title: '导出失败', description: describeFailure(error) });
    } finally {
      setExportingSql(false);
    }
  };

  const openSaveDialog = () => {
    if (!sql.trim()) {
      toast({ variant: 'warning', title: '请先输入 SQL。' });
      return;
    }
    createSaved.reset();
    setSaveName('');
    setSaveCategory('自定义');
    setSaveDescription('');
    setSaveNameError(null);
    setSaveOpen(true);
  };

  const submitSave = () => {
    const name = saveName.trim();
    if (!name) {
      setSaveNameError('请输入查询名称。');
      return;
    }
    if (name.length > 200) {
      setSaveNameError('名称最多 200 个字符。');
      return;
    }
    setSaveNameError(null);
    createSaved.mutate(
      {
        name,
        sql_text: sql.trim(),
        description: saveDescription.trim(),
        category: saveCategory.trim() || '自定义',
      },
      {
        onSuccess: (result) => {
          setSaveOpen(false);
          setSaveName('');
          setSaveDescription('');
          setSidebarTab('saved');
          toast({
            variant: 'success',
            title: `已收藏查询「${result.item.name}」`,
            description: `分类：${result.item.category}`,
          });
        },
        onError: (error) => {
          if (error.details?.field === 'name') setSaveNameError(error.message);
        },
      },
    );
  };

  const confirmDeleteSaved = () => {
    if (!deleteTarget) return;
    const name = deleteTarget.name;
    deleteSaved.mutate(deleteTarget.id, {
      onSuccess: () => {
        setDeleteTarget(null);
        toast({ variant: 'success', title: `已删除收藏「${name}」` });
      },
    });
  };

  /* -- export actions for search tabs ------------------------------ */
  const exportTasks = async () => {
    setExportingTasks(true);
    try {
      const result = await downloadExplorerTasksCsv(taskParams);
      await ensureDownload(result);
      saveDownload({ ...result, filename: null }, 'explorer-tasks.csv');
      toast({
        variant: 'success',
        title: '任务检索 CSV 已开始下载',
        description: '服务端流式生成，最多 50,000 行。',
      });
    } catch (error) {
      toast({ variant: 'error', title: '导出失败', description: describeFailure(error) });
    } finally {
      setExportingTasks(false);
    }
  };

  const exportViolations = async () => {
    setExportingViolations(true);
    try {
      const result = await downloadExplorerViolationsCsv(violationParams);
      await ensureDownload(result);
      saveDownload({ ...result, filename: null }, 'explorer-violations.csv');
      toast({
        variant: result.masked ? 'warning' : 'success',
        title: '违规检索 CSV 已开始下载',
        description: result.masked
          ? '服务端已按权限遮蔽 sql_line / support 列；最多 50,000 行。'
          : jobFilterNeedle
            ? '导出按服务端筛选条件生成；Job ID 仅过滤当前页。'
            : '服务端流式生成，最多 50,000 行。',
      });
    } catch (error) {
      toast({ variant: 'error', title: '导出失败', description: describeFailure(error) });
    } finally {
      setExportingViolations(false);
    }
  };

  /* -- render ------------------------------------------------------ */
  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">TOOLS · SUPER QUERY WORKBENCH</div>
          <h1 className="page-title">超级查询台</h1>
          <p className="page-desc">
            在只读守卫下执行 SQL，并跨作业检索任务与违规；结果可复制、筛选与导出。
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Badge tone="ok" size="sm" icon={<ShieldCheck size={10} strokeWidth={2} />}>
            只读
          </Badge>
          <Badge tone="neutral" size="sm" mono>
            {dialect}
          </Badge>
        </div>
      </div>

      <Tabs value={tab} onValueChange={(value) => setTab(value as ExplorerTab)}>
        <TabsList className="mb-4">
          <TabsTrigger value="console">
            <Code2 size={12} strokeWidth={2} aria-hidden="true" className="mr-1.5" />
            只读 SQL 控制台
          </TabsTrigger>
          <TabsTrigger value="tasks">
            <Table2 size={12} strokeWidth={2} aria-hidden="true" className="mr-1.5" />
            跨作业任务检索
          </TabsTrigger>
          <TabsTrigger value="violations">
            <ListFilter size={12} strokeWidth={2} aria-hidden="true" className="mr-1.5" />
            跨作业违规检索
          </TabsTrigger>
        </TabsList>

        {/* ========================================================== */}
        {/* Tab 1 · read-only SQL console                              */}
        {/* ========================================================== */}
        <TabsContent value="console">
          <div className="grid items-start gap-4 xl:grid-cols-[280px_minmax(0,1fr)]">
            {/* -------- Library sidebar -------- */}
            <Card className="overflow-hidden">
              <CardHeader
                eyebrow="LIBRARY"
                title="查询资源"
                description="模板、收藏与最近执行"
                actions={
                  <Button
                    size="icon"
                    variant="ghost"
                    aria-label="刷新查询资源"
                    title="刷新模板、收藏与历史"
                    onClick={refreshSidebar}
                  >
                    <RefreshCw size={12} strokeWidth={1.9} />
                  </Button>
                }
              />
              <div className="px-3 pb-3">
                <Tabs
                  value={sidebarTab}
                  onValueChange={(value) => setSidebarTab(value as SidebarTab)}
                  variant="segmented"
                >
                  <TabsList className="w-full">
                    <TabsTrigger value="templates" className="flex-1 justify-center">
                      预设模板 ({formatInteger(templates.length)})
                    </TabsTrigger>
                    <TabsTrigger value="saved" className="flex-1 justify-center">
                      我的收藏
                    </TabsTrigger>
                    <TabsTrigger value="history" className="flex-1 justify-center">
                      执行历史
                    </TabsTrigger>
                  </TabsList>

                  {/* Templates */}
                  <TabsContent value="templates" className="mt-3">
                    {templatesQuery.isPending ? (
                      <div className="p-1">
                        <SkeletonRows rows={6} />
                      </div>
                    ) : templatesQuery.isError ? (
                      <InlineError
                        title="模板加载失败"
                        error={templatesQuery.error}
                        onRetry={() => void templatesQuery.refetch()}
                      />
                    ) : templateGroups.length === 0 ? (
                      <EmptyState
                        compact
                        icon={<Code2 size={15} strokeWidth={1.7} />}
                        title="暂无预设模板"
                        description="服务端未返回该方言的模板。"
                      />
                    ) : (
                      <div className="max-h-[620px] space-y-3 overflow-y-auto overscroll-contain pr-1">
                        {templateGroups.map(([category, items]) => (
                          <div key={category}>
                            <div className="flex items-center gap-2 px-1 pb-1.5">
                              <span className="eyebrow">{category}</span>
                              <span className="h-px flex-1 bg-line" />
                              <span className="tnum text-[9.5px] text-faint">
                                {items.length}
                              </span>
                            </div>
                            <div className="space-y-1.5">
                              {items.map((template) => (
                                <div
                                  key={template.id}
                                  className="rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_40%,transparent)] p-2 transition-colors duration-[140ms] hover:border-line-strong"
                                >
                                  <button
                                    type="button"
                                    onClick={() => loadTemplate(template, false)}
                                    title={`载入模板：${template.title}`}
                                    className="block w-full text-left"
                                  >
                                    <span className="block text-[11.5px] font-medium leading-snug text-ink">
                                      {template.title}
                                    </span>
                                    <span className="mt-1 line-clamp-2 text-[10px] leading-relaxed text-muted">
                                      {template.description}
                                    </span>
                                  </button>
                                  <div className="mt-1.5 flex items-center gap-1">
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      aria-label={`载入模板 ${template.title}`}
                                      title={`载入模板 ${template.title}`}
                                      onClick={() => loadTemplate(template, false)}
                                    >
                                      载入
                                    </Button>
                                    <Button
                                      size="sm"
                                      variant="subtle"
                                      aria-label={`载入并运行模板 ${template.title}`}
                                      title={`载入并运行模板 ${template.title}`}
                                      leadingIcon={<Play size={10} strokeWidth={2.2} />}
                                      disabled={runSql.isPending}
                                      onClick={() => loadTemplate(template, true)}
                                    >
                                      运行
                                    </Button>
                                    <span className="mono ml-auto truncate text-[9px] text-faint">
                                      {template.id}
                                    </span>
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </TabsContent>

                  {/* Saved queries */}
                  <TabsContent value="saved" className="mt-3">
                    {savedQueriesQuery.isPending ? (
                      <div className="p-1">
                        <SkeletonRows rows={4} />
                      </div>
                    ) : savedQueriesQuery.isError ? (
                      <InlineError
                        title="收藏加载失败"
                        error={savedQueriesQuery.error}
                        onRetry={() => void savedQueriesQuery.refetch()}
                      />
                    ) : savedQueries.length === 0 ? (
                      <EmptyState
                        compact
                        icon={<Bookmark size={15} strokeWidth={1.7} />}
                        title="尚无收藏查询"
                        description="在控制台写好后点击「收藏查询」，即可一键召回。"
                      />
                    ) : (
                      <div className="max-h-[620px] space-y-1.5 overflow-y-auto overscroll-contain pr-1">
                        {savedQueries.map((query) => (
                          <div
                            key={query.id}
                            className="rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_40%,transparent)] p-2 transition-colors duration-[140ms] hover:border-line-strong"
                          >
                            <div className="flex items-start gap-1.5">
                              <button
                                type="button"
                                onClick={() => loadSavedQuery(query)}
                                title={`载入收藏：${query.name}`}
                                className="min-w-0 flex-1 text-left"
                              >
                                <span className="block truncate text-[11.5px] font-medium text-ink">
                                  {query.name}
                                </span>
                                <span className="mt-1 flex flex-wrap items-center gap-1.5">
                                  <Badge tone="neutral" size="sm">
                                    {query.category || '自定义'}
                                  </Badge>
                                  <span className="text-[9.5px] text-faint">
                                    {formatDateTime(query.updated_at)}
                                  </span>
                                </span>
                              </button>
                              <Button
                                size="icon"
                                variant="ghost"
                                aria-label={`删除收藏 ${query.name}`}
                                title="删除收藏"
                                onClick={() => {
                                  deleteSaved.reset();
                                  setDeleteTarget(query);
                                }}
                              >
                                <Trash2 size={12} strokeWidth={1.9} />
                              </Button>
                            </div>
                            {query.description && (
                              <p className="mt-1 line-clamp-2 text-[10px] leading-relaxed text-muted">
                                {query.description}
                              </p>
                            )}
                            <span className="mono mt-1.5 line-clamp-2 whitespace-pre-wrap break-all text-[9.5px] leading-relaxed text-faint">
                              {query.sql_text}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </TabsContent>

                  {/* Execution history */}
                  <TabsContent value="history" className="mt-3">
                    {historyQuery.isPending ? (
                      <div className="p-1">
                        <SkeletonRows rows={5} />
                      </div>
                    ) : historyQuery.isError ? (
                      <InlineError
                        title="执行历史加载失败"
                        error={historyQuery.error}
                        onRetry={() => void historyQuery.refetch()}
                      />
                    ) : historyItems.length === 0 ? (
                      <EmptyState
                        compact
                        icon={<History size={15} strokeWidth={1.7} />}
                        title="尚无执行历史"
                        description="每次运行（成功、失败或被阻止）都会记录在此。"
                      />
                    ) : (
                      <div className="max-h-[620px] space-y-1.5 overflow-y-auto overscroll-contain pr-1">
                        {historyItems.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            onClick={() => restoreHistory(item)}
                            disabled={!item.sql_text}
                            title={
                              item.sql_text
                                ? '恢复该查询到编辑器'
                                : '无 SQL 文本权限，服务端已遮蔽'
                            }
                            className="block w-full rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_40%,transparent)] p-2 text-left transition-colors duration-[140ms] hover:border-line-strong disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            <span className="flex items-center gap-1.5">
                              <HistoryStatusBadge status={item.status} />
                              <span className="mono tnum ml-auto text-[9.5px] text-faint">
                                {formatDateTime(item.created_at, { seconds: false })}
                              </span>
                            </span>
                            <span className="mono mt-1 line-clamp-2 whitespace-pre-wrap break-all text-[10px] leading-relaxed text-muted">
                              {item.sql_text ?? 'SQL 文本已遮蔽'}
                            </span>
                            <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 tnum text-[9.5px] text-faint">
                              <span>{formatInteger(item.row_count)} 行</span>
                              <span aria-hidden="true">·</span>
                              <span>{formatInteger(item.duration_ms)} ms</span>
                              {item.error && (
                                <>
                                  <span aria-hidden="true">·</span>
                                  <span
                                    className="truncate text-danger-ink"
                                    title={item.error}
                                  >
                                    {item.error}
                                  </span>
                                </>
                              )}
                            </span>
                          </button>
                        ))}
                        <p className="pt-1 text-center text-[9.5px] text-faint">
                          仅显示最近 {formatInteger(historyQuery.data?.page_size ?? 30)} 条
                        </p>
                      </div>
                    )}
                  </TabsContent>
                </Tabs>
              </div>
            </Card>

            {/* -------- Editor + results -------- */}
            <div className="min-w-0 space-y-4">
              <Card className="overflow-hidden">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
                  <div className="min-w-0">
                    <div className="eyebrow">READ-ONLY CONSOLE</div>
                    <h2 className="mt-1 text-[13px] font-semibold leading-tight tracking-[-0.005em] text-ink">
                      SQL 编辑器
                    </h2>
                    <p className="mt-0.5 text-[10.5px] text-muted">
                      单条只读语句 · 服务端 5 秒超时与行数上限保护
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      variant="primary"
                      size="md"
                      loading={runSql.isPending}
                      disabled={!sql.trim()}
                      leadingIcon={<Play size={12} strokeWidth={2.2} />}
                      onClick={() => execute()}
                    >
                      运行查询
                    </Button>
                    <Button
                      variant="secondary"
                      size="md"
                      loading={exportingSql}
                      disabled={!sql.trim() || runSql.isPending}
                      leadingIcon={<Download size={12} strokeWidth={1.9} />}
                      onClick={() => void exportSql()}
                    >
                      导出 CSV
                    </Button>
                    <Button
                      variant="secondary"
                      size="md"
                      disabled={!sql.trim()}
                      leadingIcon={<BookmarkPlus size={12} strokeWidth={1.9} />}
                      onClick={openSaveDialog}
                    >
                      收藏查询
                    </Button>
                    <Button
                      variant="ghost"
                      size="md"
                      disabled={!sql && !runSql.data && !runSql.error}
                      leadingIcon={<Eraser size={12} strokeWidth={1.9} />}
                      onClick={clearConsole}
                    >
                      清空
                    </Button>
                  </div>
                </div>

                <div className="px-4 py-3">
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center gap-1.5 rounded-[3px] border border-[color-mix(in_srgb,var(--ok)_24%,transparent)] bg-ok-soft px-2 py-1 text-[10px] leading-none text-ok-ink">
                      <ShieldCheck size={11} strokeWidth={2} aria-hidden="true" />
                      只读守卫 · SELECT / WITH / SHOW / EXPLAIN · 最多返回{' '}
                      {READONLY_MAX_ROWS} 行
                    </span>
                    <span className="ml-auto inline-flex items-center gap-1.5 text-[10px] text-faint">
                      <span className="kbd">⌘ / Ctrl</span>
                      <span className="kbd">↵</span>
                      <span>运行</span>
                    </span>
                  </div>

                  <textarea
                    ref={textareaRef}
                    value={sql}
                    onChange={(event) => setSql(event.target.value)}
                    onKeyDown={(event) => {
                      if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                        event.preventDefault();
                        if (!runSql.isPending) execute();
                      }
                    }}
                    placeholder={`-- 只读 SQL（${dialect}）\nSELECT task_id, job_id, status\nFROM linting_tasks\nORDER BY created_at DESC\nLIMIT 100;`}
                    spellCheck={false}
                    autoComplete="off"
                    autoCapitalize="off"
                    maxLength={100_000}
                    aria-label="只读 SQL 编辑器"
                    className="mono min-h-[280px] w-full resize-y rounded-[4px] border border-line-strong bg-panel px-3 py-2.5 text-[12px] leading-[1.65] text-ink outline-none transition-colors duration-[140ms] placeholder:text-faint focus:border-accent focus:ring-2 focus:ring-accent-soft"
                  />

                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-faint">
                    <span className="tnum">
                      {formatInteger(sql.length)} 字符 · {formatInteger(sqlLineCount)} 行
                    </span>
                    <span>
                      {runSql.isPending
                        ? '正在执行…'
                        : runSql.data
                          ? `上次执行 ${formatInteger(runSql.data.duration_ms)} ms · ${formatInteger(runSql.data.row_count)} 行`
                          : '尚未执行'}
                    </span>
                  </div>
                </div>
              </Card>

              {/* -------- Result panel -------- */}
              <Card className="overflow-hidden">
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line px-4 py-2.5">
                  <div className="min-w-0">
                    <div className="eyebrow">RESULT SET</div>
                    <h2 className="mt-0.5 text-[13px] font-semibold leading-tight text-ink">
                      查询结果
                    </h2>
                  </div>
                  {runSql.data && !runSql.isPending && !runSql.error && (
                    <div className="ml-auto flex flex-wrap items-center gap-x-4 gap-y-1 text-[10.5px] text-faint">
                      <span className="inline-flex items-baseline gap-1.5">
                        <span className="eyebrow">行数</span>
                        <span className="tnum text-[12px] text-ink">
                          {formatInteger(runSql.data.row_count)}
                        </span>
                      </span>
                      <span className="inline-flex items-baseline gap-1.5">
                        <span className="eyebrow">耗时</span>
                        <span className="mono tnum text-[11px] text-ink">
                          {formatInteger(runSql.data.duration_ms)} ms
                        </span>
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <span className="eyebrow">方言</span>
                        <Badge tone="accent" size="sm" mono>
                          {runSql.data.dialect}
                        </Badge>
                      </span>
                      {runSql.data.masked && (
                        <Badge tone="muted" size="sm">
                          SQL 文本已遮蔽
                        </Badge>
                      )}
                      {runSql.data.truncated && (
                        <Badge tone="warn" size="sm" dot>
                          已截断 · 上限 {formatInteger(runSql.data.max_rows)} 行
                        </Badge>
                      )}
                    </div>
                  )}
                </div>

                {runSql.data?.truncated && !runSql.isPending && !runSql.error && (
                  <div className="flex items-start gap-2 border-b border-[color-mix(in_srgb,var(--warn)_24%,transparent)] bg-warn-soft px-4 py-2 text-[10.5px] leading-relaxed text-warn-ink">
                    <AlertTriangle
                      size={11}
                      strokeWidth={1.9}
                      aria-hidden="true"
                      className="mt-0.5 shrink-0"
                    />
                    结果已截断：仅返回前 {formatInteger(runSql.data.max_rows)} 行。请缩小条件，或使用「导出
                    CSV」（最多 {formatInteger(SQL_EXPORT_MAX_ROWS)} 行）。
                  </div>
                )}

                {runSql.data &&
                  runSql.data.rows.length > 0 &&
                  !runSql.isPending &&
                  !runSql.error && (
                  <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
                    <span className="tnum text-[10px] text-faint">
                      显示 {formatInteger(filteredResultRows.length)} /{' '}
                      {formatInteger(runSql.data.rows.length)} 行
                    </span>
                    <Input
                      value={resultFilter}
                      onChange={(event) => setResultFilter(event.target.value)}
                      placeholder="快速筛选结果…"
                      aria-label="快速筛选查询结果"
                      leading={<Search size={11} strokeWidth={2} />}
                      containerClassName="ml-auto w-[220px]"
                    />
                  </div>
                )}

                {runSql.isPending ? (
                  <div className="space-y-3 p-4">
                    <div className="flex items-center gap-2 text-[10px] text-faint">
                      <span className="live-dot" aria-hidden="true" />
                      正在执行只读查询…
                    </div>
                    <SkeletonRows rows={7} />
                  </div>
                ) : runSql.error ? (
                  <ConsoleErrorAlert error={runSql.error} onRetry={() => execute()} />
                ) : runSql.data ? (
                  runSql.data.rows.length === 0 ? (
                    <EmptyState
                      compact
                      icon={<CheckCircle2 size={16} strokeWidth={1.7} />}
                      title="查询成功，未返回行"
                      description="调整 WHERE 条件或时间范围后重试。"
                    />
                  ) : filteredResultRows.length === 0 ? (
                    <EmptyState
                      compact
                      icon={<Search size={15} strokeWidth={1.7} />}
                      title="无匹配行"
                      description="快速筛选未命中任何单元格；清除筛选后可查看全部返回行。"
                      action={
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setResultFilter('')}
                        >
                          清除筛选
                        </Button>
                      }
                    />
                  ) : (
                    <div className="max-h-[560px] overflow-auto overscroll-contain">
                      <table className="data-table min-w-full">
                        <thead>
                          <tr>
                            {resultColumns.map((column) => (
                              <th
                                key={column}
                                scope="col"
                                className="mono sticky top-0 z-10 bg-panel"
                              >
                                {column}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {filteredResultRows.map((row, index) => (
                            <tr key={index}>
                              {resultColumns.map((column) => (
                                <CopyableCell
                                  key={column}
                                  column={column}
                                  value={row[column] ?? null}
                                  onCopy={copyCell}
                                />
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )
                ) : (
                  <EmptyState
                    icon={<Terminal size={16} strokeWidth={1.7} />}
                    title="等待运行"
                    description="输入只读 SQL 后按 ⌘ / Ctrl + ↵ 执行；结果将在此以可复制表格展示。"
                  />
                )}
              </Card>
            </div>
          </div>
        </TabsContent>

        {/* ========================================================== */}
        {/* Tab 2 · cross-job task search                              */}
        {/* ========================================================== */}
        <TabsContent value="tasks">
          <div className="space-y-4">
            <FilterSurface
              actions={
                <>
                  <Button
                    variant="ghost"
                    size="md"
                    leadingIcon={<RefreshCw size={12} strokeWidth={1.9} />}
                    onClick={resetTasks}
                  >
                    重置
                  </Button>
                  <Button
                    variant="secondary"
                    size="md"
                    loading={exportingTasks}
                    leadingIcon={<Download size={12} strokeWidth={1.9} />}
                    onClick={() => void exportTasks()}
                  >
                    导出 CSV
                  </Button>
                </>
              }
              note={
                <>
                  <span>
                    读模型检索 · 按 Job 创建时间取最近{' '}
                    {EXPLORER_WINDOW_DAYS[taskFilters.window]} 天 · 每页最多 100 行
                  </span>
                  {tasksQuery.data?.degraded && (
                    <Badge tone="warn" size="sm">
                      降级 · 读模型
                    </Badge>
                  )}
                  {tasksQuery.isFetching && !tasksQuery.isPending && (
                    <span className="text-faint">检索中…</span>
                  )}
                  {tasksQuery.data && (
                    <span className="tnum ml-auto">
                      共 {formatInteger(tasksQuery.data.total)} 条
                    </span>
                  )}
                </>
              }
            >
              <Input
                label="关键词"
                value={taskFilters.q}
                onChange={(event) => patchTask({ q: event.target.value })}
                placeholder="任务 / Job / 文件 / 错误"
                maxLength={200}
                containerClassName="w-[190px]"
              />
              <Select
                label="状态"
                value={taskFilters.status}
                onChange={(event) => patchTask({ status: event.target.value })}
                options={TASK_STATUS_OPTIONS}
                placeholder="全部状态"
                containerClassName="w-[150px]"
              />
              <Select
                label="失败类别"
                value={taskFilters.failure_class}
                onChange={(event) =>
                  patchTask({ failure_class: event.target.value })
                }
                options={FAILURE_CLASS_OPTIONS}
                placeholder="全部类别"
                containerClassName="w-[165px]"
              />
              <Input
                label="产品"
                value={taskFilters.product_name}
                onChange={(event) =>
                  patchTask({ product_name: event.target.value })
                }
                placeholder="product_name"
                maxLength={255}
                containerClassName="w-[150px]"
              />
              <Input
                label="用户"
                value={taskFilters.user_id}
                onChange={(event) => patchTask({ user_id: event.target.value })}
                placeholder="user_id"
                maxLength={255}
                containerClassName="w-[140px]"
              />
              <Input
                label="方言"
                value={taskFilters.dialect}
                onChange={(event) => patchTask({ dialect: event.target.value })}
                placeholder="hive / gbase8a"
                mono
                maxLength={50}
                containerClassName="w-[120px]"
              />
              <Input
                label="批次号"
                value={taskFilters.boc_batch_number}
                onChange={(event) =>
                  patchTask({ boc_batch_number: event.target.value })
                }
                placeholder="boc_batch_number"
                mono
                maxLength={255}
                containerClassName="w-[155px]"
              />
              <Input
                label="最小违规数"
                type="number"
                min={0}
                step={1}
                value={taskFilters.min_violations}
                onChange={(event) =>
                  patchTask({ min_violations: event.target.value })
                }
                placeholder="0"
                mono
                containerClassName="w-[105px]"
              />
              <div>
                <span className="mb-1.5 block text-[11px] font-medium text-muted">
                  时间窗口
                </span>
                <Segmented
                  value={taskFilters.window}
                  options={WINDOW_ITEMS}
                  onChange={(window) => patchTask({ window })}
                  ariaLabel="任务检索时间窗口"
                />
              </div>
              <div>
                <span className="mb-1.5 block text-[11px] font-medium text-muted">
                  阻断
                </span>
                <ToggleChip
                  active={taskFilters.only_blocking}
                  onClick={() =>
                    patchTask({ only_blocking: !taskFilters.only_blocking })
                  }
                  title="仅显示存在 BLOCKER / CRITICAL 违规的任务"
                >
                  仅阻断违规
                </ToggleChip>
              </div>
              <div className="flex items-end gap-1.5">
                <Select
                  label="排序"
                  value={taskFilters.sort}
                  onChange={(event) =>
                    patchTask({ sort: event.target.value as ExplorerTaskSort })
                  }
                  options={SORT_OPTIONS}
                  containerClassName="w-[128px]"
                />
                <Button
                  size="md"
                  variant="secondary"
                  aria-label={taskFilters.order === 'desc' ? '降序' : '升序'}
                  title={taskFilters.order === 'desc' ? '当前降序 · 点击切换' : '当前升序 · 点击切换'}
                  onClick={() =>
                    patchTask({
                      order: taskFilters.order === 'desc' ? 'asc' : 'desc',
                    })
                  }
                >
                  {taskFilters.order === 'desc' ? (
                    <ArrowDown size={13} strokeWidth={1.9} />
                  ) : (
                    <ArrowUp size={13} strokeWidth={1.9} />
                  )}
                </Button>
              </div>
            </FilterSurface>

            <Card className="overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="eyebrow">TASK SEARCH</span>
                  <span className="text-[10px] text-faint">跨作业任务检索</span>
                </div>
                {tasksQuery.data && (
                  <span className="tnum text-[10px] text-faint">
                    共 {formatInteger(tasksQuery.data.total)} 条 · 当前页{' '}
                    {formatInteger(tasks.length)} 条
                  </span>
                )}
              </div>

              {tasksQuery.isPending ? (
                <div className="p-4">
                  <SkeletonRows rows={8} />
                </div>
              ) : tasksQuery.isError ? (
                <InlineError
                  title="任务检索失败"
                  error={tasksQuery.error}
                  onRetry={() => void tasksQuery.refetch()}
                />
              ) : tasks.length === 0 ? (
                <EmptyState
                  compact
                  icon={<Search size={15} strokeWidth={1.7} />}
                  title="无匹配任务"
                  description="调整关键词、状态或时间窗口后重试。"
                  action={
                    <Button size="sm" variant="secondary" onClick={resetTasks}>
                      清除筛选
                    </Button>
                  }
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="data-table min-w-[1180px]">
                    <thead>
                      <tr>
                        <th>Task ID</th>
                        <th>文件</th>
                        <th>Job</th>
                        <th>状态</th>
                        <th>失败类别</th>
                        <th>产品 / 用户</th>
                        <th>方言</th>
                        <th>违规</th>
                        <th>耗时 / 尝试</th>
                        <th>错误</th>
                        <th>更新</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tasks.map((task) => {
                        const blocking =
                          (task.sev_blocker ?? 0) + (task.sev_critical ?? 0);
                        return (
                          <tr key={task.task_id}>
                            <td>
                              <span
                                className="mono block max-w-[180px] truncate text-[11px] text-ink"
                                title={task.task_id}
                              >
                                {task.task_id}
                              </span>
                            </td>
                            <td>
                              <span
                                className="block max-w-[170px] truncate text-[11px]"
                                title={task.file_name ?? task.source_file_path ?? undefined}
                              >
                                {task.file_name ?? '—'}
                              </span>
                            </td>
                            <td>
                              <JobLink jobId={task.job_id} />
                              <span className="mt-0.5 block text-[9.5px] text-faint">
                                {jobStatusLabel(task.job_status)}
                              </span>
                            </td>
                            <td>
                              <TaskStatusPill status={task.status} />
                            </td>
                            <td>
                              <FailureBadge code={task.failure_class} />
                            </td>
                            <td>
                              <span
                                className="block max-w-[140px] truncate text-[11px] text-ink"
                                title={task.product_name}
                              >
                                {task.product_name || '—'}
                              </span>
                              <span
                                className="mono mt-0.5 block max-w-[140px] truncate text-[9.5px] text-faint"
                                title={task.user_id}
                              >
                                {task.user_id || '—'}
                              </span>
                            </td>
                            <td>
                              <span className="mono text-[10.5px]">{task.dialect}</span>
                            </td>
                            <td>
                              <div className="flex w-[118px] items-center justify-between gap-2 text-[10.5px]">
                                <span className="tnum text-ink">
                                  {formatInteger(task.total_violations)}
                                </span>
                                {blocking > 0 && (
                                  <span className="tnum text-danger-ink">
                                    阻断 {formatInteger(blocking)}
                                  </span>
                                )}
                              </div>
                              <SeverityBar
                                counts={{
                                  blocker: task.sev_blocker,
                                  critical: task.sev_critical,
                                  major: task.sev_major,
                                  minor: task.sev_minor,
                                  info: task.sev_info,
                                  unknown: task.sev_unknown,
                                }}
                                height={3}
                                className="mt-1 w-[118px]"
                              />
                            </td>
                            <td>
                              <span
                                className="block text-[11px] text-faint"
                                title={`跨作业检索不返回服务端耗时；起止（源库）：${formatDateTime(
                                  task.started_at,
                                )} → ${formatDateTime(task.finished_at)}`}
                              >
                                —
                              </span>
                              <span className="tnum mt-0.5 block text-[9.5px] text-faint">
                                尝试 {formatInteger(task.attempt_count ?? 0)}
                              </span>
                            </td>
                            <td>
                              <TaskErrorCell task={task} />
                            </td>
                            <td>
                              <span className="mono tnum whitespace-nowrap text-[10px] text-faint">
                                {formatDateTime(task.src_updated_at, {
                                  seconds: false,
                                })}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              <Pagination
                page={taskFilters.page}
                pageSize={taskFilters.page_size}
                total={tasksQuery.data?.total ?? 0}
                hasNext={tasksQuery.data?.has_next}
                onPageChange={(page) => patchTask({ page })}
                onPageSizeChange={(pageSize) =>
                  patchTask({ page_size: pageSize, page: 1 })
                }
                disabled={tasksQuery.isFetching}
                className="border-t border-line px-3"
              />
            </Card>
          </div>
        </TabsContent>

        {/* ========================================================== */}
        {/* Tab 3 · cross-job violation search                         */}
        {/* ========================================================== */}
        <TabsContent value="violations">
          <div className="space-y-4">
            <FilterSurface
              actions={
                <>
                  <Button
                    variant="ghost"
                    size="md"
                    leadingIcon={<RefreshCw size={12} strokeWidth={1.9} />}
                    onClick={resetViolations}
                  >
                    重置
                  </Button>
                  <Button
                    variant="secondary"
                    size="md"
                    loading={exportingViolations}
                    leadingIcon={<Download size={12} strokeWidth={1.9} />}
                    onClick={() => void exportViolations()}
                  >
                    导出 CSV
                  </Button>
                </>
              }
              note={
                <>
                  <span>
                    服务端按最近 {EXPLORER_WINDOW_DAYS[violationFilters.window]} 天内的 Job
                    检索（最多扫描 200 个 Job）
                  </span>
                  {violationMasked && (
                    <Badge tone="muted" size="sm">
                      SQL 文本已遮蔽
                    </Badge>
                  )}
                  {jobFilterNeedle && (
                    <span className="inline-flex items-center gap-1 text-warn-ink">
                      <AlertTriangle size={10} strokeWidth={2} aria-hidden="true" />
                      Job ID 仅过滤当前页（服务端检索不支持 job_id 参数）
                    </span>
                  )}
                  {violationsQuery.isFetching && !violationsQuery.isPending && (
                    <span className="text-faint">检索中…</span>
                  )}
                  {violationsQuery.data && (
                    <span className="tnum ml-auto">
                      扫描 {formatInteger(violationsQuery.data.scanned_jobs)} 个 Job · 共{' '}
                      {formatInteger(violationsQuery.data.total)} 条
                    </span>
                  )}
                </>
              }
            >
              <Input
                label="规则代码"
                value={violationFilters.rule_code}
                onChange={(event) =>
                  patchViolation({ rule_code: event.target.value })
                }
                placeholder="如 L003 / AM04"
                mono
                maxLength={50}
                containerClassName="w-[160px]"
              />
              <Select
                label="严重级别"
                value={violationFilters.severity_level}
                onChange={(event) =>
                  patchViolation({ severity_level: event.target.value })
                }
                options={SEVERITY_OPTIONS}
                placeholder="全部级别"
                containerClassName="w-[160px]"
              />
              <Input
                label="Job ID"
                value={violationFilters.job_id}
                onChange={(event) =>
                  patchViolation({ job_id: event.target.value })
                }
                placeholder="当前页筛选"
                mono
                maxLength={255}
                containerClassName="w-[210px]"
              />
              <Input
                label="关键词"
                value={violationFilters.text}
                onChange={(event) => patchViolation({ text: event.target.value })}
                placeholder="规则 / 描述 / SQL / Task ID"
                maxLength={200}
                containerClassName="w-[230px]"
              />
              <div>
                <span className="mb-1.5 block text-[11px] font-medium text-muted">
                  时间窗口
                </span>
                <Segmented
                  value={violationFilters.window}
                  options={WINDOW_ITEMS}
                  onChange={(window) => patchViolation({ window })}
                  ariaLabel="违规检索时间窗口"
                />
              </div>
              <div>
                <span className="mb-1.5 block text-[11px] font-medium text-muted">
                  申诉
                </span>
                <ToggleChip
                  active={violationFilters.include_appealed}
                  onClick={() =>
                    patchViolation({
                      include_appealed: !violationFilters.include_appealed,
                    })
                  }
                  title="包含已被申诉的违规记录"
                >
                  包含已申诉
                </ToggleChip>
              </div>
            </FilterSurface>

            <Card className="overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
                <div className="flex items-center gap-2">
                  <span className="eyebrow">VIOLATION SEARCH</span>
                  <span className="text-[10px] text-faint">跨作业违规检索</span>
                </div>
                {violationsQuery.data && (
                  <span className="tnum text-[10px] text-faint">
                    共 {formatInteger(violationsQuery.data.total)} 条
                    {jobFilterNeedle &&
                      ` · 当前页匹配 ${formatInteger(visibleViolations.length)} 条`}
                  </span>
                )}
              </div>

              {violationsQuery.isPending ? (
                <div className="p-4">
                  <SkeletonRows rows={8} />
                </div>
              ) : violationsQuery.isError ? (
                <InlineError
                  title="违规检索失败"
                  error={violationsQuery.error}
                  onRetry={() => void violationsQuery.refetch()}
                />
              ) : visibleViolations.length === 0 ? (
                <EmptyState
                  compact
                  icon={<ListFilter size={15} strokeWidth={1.7} />}
                  title={
                    jobFilterNeedle && violationRows.length > 0
                      ? '当前页无匹配 Job'
                      : '无匹配违规'
                  }
                  description={
                    jobFilterNeedle && violationRows.length > 0
                      ? 'Job ID 仅过滤当前页；可翻页或改用关键词检索。'
                      : '调整规则、级别或时间窗口后重试。'
                  }
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={resetViolations}
                    >
                      清除筛选
                    </Button>
                  }
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="data-table min-w-[1120px]">
                    <thead>
                      <tr>
                        <th>严重级别</th>
                        <th>规则</th>
                        <th>Job / Task</th>
                        <th>行号</th>
                        <th>描述</th>
                        <th>SQL 行</th>
                        <th>申诉</th>
                        <th>时间</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleViolations.map((row: ExplorerViolationRow) => (
                        <tr key={row.id}>
                          <td>
                            <Badge
                              severity={row.severity_level ?? 'UNKNOWN'}
                              size="sm"
                              title={row.severity_level ?? 'severity_level = NULL'}
                            >
                              {severityLabel(row.severity_level)}
                            </Badge>
                          </td>
                          <td>
                            <span className="mono block max-w-[120px] truncate text-[11px] text-ink">
                              {row.rule_code}
                            </span>
                            <span
                              className="mt-0.5 block max-w-[190px] truncate text-[9.5px] text-faint"
                              title={row.rule_name ?? undefined}
                            >
                              {row.rule_name ?? '—'}
                            </span>
                          </td>
                          <td>
                            <JobLink jobId={row.job_id} />
                            <span
                              className="mono mt-0.5 block max-w-[160px] truncate text-[9.5px] text-faint"
                              title={row.task_id}
                            >
                              {row.task_id}
                            </span>
                          </td>
                          <td>
                            <span className="mono tnum whitespace-nowrap text-[10.5px] text-muted">
                              {row.line_no ?? '—'}
                              {row.line_no !== null &&
                              row.line_pos !== null &&
                              row.line_pos !== undefined
                                ? `:${row.line_pos}`
                                : ''}
                            </span>
                          </td>
                          <td>
                            <span
                              className="line-clamp-2 max-w-[320px] text-[11px] leading-relaxed"
                              title={row.description ?? undefined}
                            >
                              {row.description ?? '—'}
                            </span>
                          </td>
                          <td>
                            <MaskedField
                              value={row.sql_line}
                              masked={violationMasked}
                              compact
                              className="max-w-[260px]"
                            />
                          </td>
                          <td>
                            {isTruthy(row.is_appealed) ? (
                              <Badge tone="warn" size="sm" dot>
                                已申诉
                              </Badge>
                            ) : (
                              <span className="text-[10px] text-faint">—</span>
                            )}
                          </td>
                          <td>
                            <span className="mono tnum whitespace-nowrap text-[10px] text-faint">
                              {formatDateTime(row.created_at, { seconds: false })}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <Pagination
                page={violationFilters.page}
                pageSize={violationFilters.page_size}
                total={violationsQuery.data?.total ?? 0}
                hasNext={violationsQuery.data?.has_next}
                onPageChange={(page) => patchViolation({ page })}
                onPageSizeChange={(pageSize) =>
                  patchViolation({ page_size: pageSize, page: 1 })
                }
                disabled={violationsQuery.isFetching}
                className="border-t border-line px-3"
              />
            </Card>
          </div>
        </TabsContent>
      </Tabs>

      {/* -------- Save query dialog -------- */}
      <Dialog
        open={saveOpen}
        onOpenChange={(open) => {
          setSaveOpen(open);
          if (!open) setSaveNameError(null);
        }}
        labelledBy={saveTitleId}
        describedBy={saveDescId}
        closeOnScrim={!createSaved.isPending}
        closeOnEscape={!createSaved.isPending}
        className="max-w-[560px]"
      >
        <div className="shrink-0 border-b border-line px-5 py-4">
          <div className="eyebrow">SAVE QUERY</div>
          <h2
            id={saveTitleId}
            className="mt-1 text-[14px] font-semibold leading-tight text-ink"
          >
            收藏当前查询
          </h2>
          <p id={saveDescId} className="mt-1 text-[11px] leading-relaxed text-muted">
            保存后可在「我的收藏」一键载入；名称必须唯一，且仅允许单条只读语句。
          </p>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <div className="space-y-3">
            <Input
              label="查询名称"
              required
              value={saveName}
              onChange={(event) => {
                setSaveName(event.target.value);
                if (saveNameError) setSaveNameError(null);
              }}
              placeholder="如：积压 Job 排行"
              maxLength={200}
              autoFocus
              error={saveNameError ?? undefined}
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <Input
                  label="分类"
                  value={saveCategory}
                  onChange={(event) => setSaveCategory(event.target.value)}
                  list={categoryListId}
                  placeholder="自定义"
                  maxLength={50}
                />
                <datalist id={categoryListId}>
                  {categoryOptions.map((category) => (
                    <option key={category} value={category} />
                  ))}
                </datalist>
              </div>
              <Input
                label="说明（可选）"
                value={saveDescription}
                onChange={(event) => setSaveDescription(event.target.value)}
                placeholder="用途、口径或注意事项"
                maxLength={500}
              />
            </div>
          </div>

          <div className="mt-3">
            <div className="eyebrow mb-1">SQL 预览</div>
            <pre className="panel-inset mono max-h-[180px] overflow-auto whitespace-pre-wrap break-words p-2.5 text-[10.5px] leading-relaxed text-muted">
              {sql.trim()}
            </pre>
          </div>

          {createSaved.error && createSaved.error.details?.field !== 'name' && (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-2.5 py-2 text-[10.5px] leading-relaxed text-danger-ink"
            >
              <AlertTriangle
                size={11}
                strokeWidth={1.9}
                aria-hidden="true"
                className="mt-0.5 shrink-0"
              />
              {createSaved.error.message}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-line px-5 py-3">
          <span className="mono tnum text-[10px] text-faint">
            {formatInteger(sql.length)} 字符
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              onClick={() => setSaveOpen(false)}
              disabled={createSaved.isPending}
            >
              取消
            </Button>
            <Button
              variant="primary"
              loading={createSaved.isPending}
              leadingIcon={<BookmarkPlus size={12} strokeWidth={1.9} />}
              onClick={submitSave}
            >
              保存收藏
            </Button>
          </div>
        </div>
      </Dialog>

      {/* -------- Delete saved query dialog -------- */}
      <Dialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        labelledBy={deleteTitleId}
        closeOnScrim={!deleteSaved.isPending}
        closeOnEscape={!deleteSaved.isPending}
        className="max-w-[440px]"
      >
        <div className="shrink-0 border-b border-line px-5 py-4">
          <div className="eyebrow">DELETE SAVED QUERY</div>
          <h2
            id={deleteTitleId}
            className="mt-1 text-[14px] font-semibold leading-tight text-ink"
          >
            删除收藏查询
          </h2>
        </div>
        <div className="px-5 py-4">
          <p className="text-[12px] leading-relaxed text-muted">
            确认删除收藏「
            <span className="font-medium text-ink">{deleteTarget?.name}</span>
            」？该操作不可撤销，已保存的 SQL 将从收藏中移除。
          </p>
          {deleteSaved.error && (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-2.5 py-2 text-[10.5px] leading-relaxed text-danger-ink"
            >
              <AlertTriangle
                size={11}
                strokeWidth={1.9}
                aria-hidden="true"
                className="mt-0.5 shrink-0"
              />
              {deleteSaved.error.message}
            </div>
          )}
        </div>
        <div className="flex shrink-0 justify-end gap-2 border-t border-line px-5 py-3">
          <Button
            variant="ghost"
            onClick={() => setDeleteTarget(null)}
            disabled={deleteSaved.isPending}
          >
            取消
          </Button>
          <Button
            variant="danger"
            loading={deleteSaved.isPending}
            leadingIcon={<Trash2 size={12} strokeWidth={1.9} />}
            onClick={confirmDeleteSaved}
          >
            删除
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
