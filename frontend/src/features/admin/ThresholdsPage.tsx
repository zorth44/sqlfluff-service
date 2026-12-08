import { useEffect, useMemo, useRef, useState } from 'react';
import { z } from 'zod';
import {
  Activity,
  AlertTriangle,
  Database,
  Info,
  RotateCcw,
  Save,
  SlidersHorizontal,
  Timer,
} from 'lucide-react';
import type { SlowQueryRow, UpstreamCallRow } from '@/api/types';
import {
  useDemoReset,
  useSlowQueries,
  useThresholds,
  useUpdateThresholds,
  useUpstreamCalls,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { useUrlFilters } from '@/lib/urlState';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';
import { formatDurationMs, formatInteger } from '@/lib/format';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { SkeletonRows } from '@/components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import { useToast } from '@/components/ui/Toast';
import { Pagination } from '@/components/data/Pagination';
import { ConfirmActionDialog } from '@/components/overlays/ConfirmActionDialog';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';

const copy = {
  eyebrow: 'ADMIN · 告警阈值',
  thresholdsTab: '告警阈值配置',
  diagnosticsTab: '系统诊断',
  thresholdsTitle: '告警阈值',
  thresholdsDescription: '队列、Worker、SLA 与完整性检查的告警边界；保存后立即生效。',
  save: '保存阈值',
  saving: '保存中…',
  saved: '阈值已保存',
  saveFailed: '阈值保存失败',
  resetToSaved: '还原修改',
  unsaved: '有未保存的修改',
  synced: '已与服务端同步',
  updatedAt: '更新时间',
  updatedBy: '更新人',
  invalidNumber: '请输入数字。',
  fieldMin: (min: number) => `不能小于 ${min}。`,
  fieldMax: (max: number) => `不能大于 ${max}。`,
  deadMustExceedSilent: '失联阈值必须大于静默阈值。',
  unknownKeys: (count: number) =>
    `${formatInteger(count)} 个未在此表单中展示的配置键将原样保留。`,
  nestedNote: '已检测到分组配置结构；保存时会保持分组形状不变。',
  loadFailed: '阈值加载失败',
  retry: '重试',
  noPermission: '仅管理员可修改阈值。',
  diagnosticsTitle: '系统诊断',
  diagnosticsDescription: '慢查询环形缓冲与上游调用记录；用于定位 BFF 自身的性能问题。',
  slowQueries: '慢查询日志',
  slowQueriesHint: '超过 500 ms 的 SQL 语句由服务端记录。',
  upstreamCalls: '上游调用日志',
  upstreamCallsHint: '固定端点白名单内的上游请求、状态与耗时。',
  statement: '语句',
  tier: '层级',
  duration: '耗时',
  rowCount: '行数',
  endpoint: '端点',
  requestId: '请求 ID',
  target: '目标',
  method: '方法',
  path: '路径',
  status: '状态',
  serviceRequestId: 'service_request_id',
  error: '错误',
  noSlowQueries: '暂无慢查询记录',
  noUpstreamCalls: '暂无上游调用记录',
  slowLoadFailed: '慢查询加载失败',
  upstreamLoadFailed: '上游调用加载失败',
  demoTitle: '演示数据重置',
  demoDescription: '将演示服务库与控制台读模型恢复到初始种子；用户与审计日志保留。',
  demoBadge: 'DEMO ONLY',
  demoReset: '重置演示数据',
  demoResetTitle: '重置演示环境数据',
  demoResetDescription: '该操作仅影响演示数据库，不会触碰任何生产数据。',
  demoConsequence1: '清空并重建演示任务、任务文件、违规与规则聚合。',
  demoConsequence2: '健康快照、Worker 快照与完整性运行记录将被重建。',
  demoConsequence3: '用户、审计日志与会话保持不变。',
  demoType: 'RESET',
  demoConfirm: '重置演示数据',
  demoDone: '演示数据已重置',
  demoFailed: '演示数据重置失败',
  demoModeHint: '演示模式由 /meta 的 demo_mode 控制。',
  slowTierHint: 'T0/T1/T2/T3 查询层级',
  queryTime: '时间',
  latencyWarn: '慢查询',
  allGood: '暂无记录',
  noRows: '—',
  diagnosticsNote: '诊断缓冲区仅保留最近记录；服务端按 retention 策略清理。',
};

const thresholdsSchema = z.object({
  tab: z.enum(['thresholds', 'diagnostics']).default('thresholds'),
});

type GroupId = 'queue' | 'workers' | 'sla' | 'quality' | 'integrity';

interface ThresholdField {
  key: string;
  group: GroupId;
  label: string;
  hint: string;
  unit: string;
  min: number;
  max: number;
  step: string;
  defaultValue: number;
}

const GROUPS: Array<{ id: GroupId; label: string; description: string }> = [
  {
    id: 'queue',
    label: '队列',
    description: '积压、退避与最老待处理任务的告警边界。',
  },
  {
    id: 'workers',
    label: 'Worker',
    description: '心跳静默与失联阈值；与 Worker 状态标签保持一致。',
  },
  {
    id: 'sla',
    label: 'SLA',
    description: '队列等待 P95 与超 30 分钟任务数的告警边界。',
  },
  {
    id: 'quality',
    label: '质量',
    description: '失败率与阻断级违规的窗口阈值。',
  },
  {
    id: 'integrity',
    label: '完整性',
    description: '卡滞受理、收尾滞后与完整性问题的告警边界。',
  },
];

const THRESHOLD_FIELDS: ThresholdField[] = [
  {
    key: 'jobs_open_warn',
    group: 'queue',
    label: '未完成作业告警',
    hint: '未完成作业数超过该值时触发队列告警。',
    unit: '个',
    min: 0,
    max: 1_000_000,
    step: '1',
    defaultValue: 20,
  },
  {
    key: 'tasks_pending_warn',
    group: 'queue',
    label: '待处理任务告警',
    hint: 'PENDING 任务数超过该值时告警。',
    unit: '个',
    min: 0,
    max: 1_000_000,
    step: '1',
    defaultValue: 100,
  },
  {
    key: 'worker_silent_s',
    group: 'workers',
    label: 'Worker 静默阈值',
    hint: '心跳年龄超过该值标记为静默。',
    unit: '秒',
    min: 30,
    max: 3_600,
    step: '1',
    defaultValue: 90,
  },
  {
    key: 'worker_dead_s',
    group: 'workers',
    label: 'Worker 失联阈值',
    hint: '心跳年龄超过该值标记为失联。',
    unit: '秒',
    min: 60,
    max: 86_400,
    step: '1',
    defaultValue: 600,
  },
  {
    key: 'queue_wait_p95_ms_warn',
    group: 'sla',
    label: '队列等待 P95 告警',
    hint: '成功任务队列等待 P95 超过该值时告警。',
    unit: '毫秒',
    min: 0,
    max: 86_400_000,
    step: '100',
    defaultValue: 300_000,
  },
  {
    key: 'over_30m_warn',
    group: 'sla',
    label: '超过 30 分钟任务告警',
    hint: '进程耗时超过 30 分钟的任务数超过该值时告警。',
    unit: '个',
    min: 0,
    max: 1_000_000,
    step: '1',
    defaultValue: 1,
  },
  {
    key: 'failure_rate_warn',
    group: 'quality',
    label: '失败率告警',
    hint: '0–1 的比例；失败率超过该值时告警。',
    unit: '比例',
    min: 0,
    max: 1,
    step: '0.001',
    defaultValue: 0.15,
  },
  {
    key: 'blocking_warn',
    group: 'quality',
    label: '阻断级违规告警',
    hint: '窗口内 BLOCKER + CRITICAL 命中超过该值时告警。',
    unit: '条',
    min: 0,
    max: 1_000_000,
    step: '1',
    defaultValue: 1,
  },
  {
    key: 'finalizing_warn_s',
    group: 'integrity',
    label: '收尾滞后告警',
    hint: 'PROCESSING 且无在途任务的持续时间超过该值时告警。',
    unit: '秒',
    min: 60,
    max: 3_600,
    step: '1',
    defaultValue: 240,
  },
  {
    key: 'accepted_warn_s',
    group: 'integrity',
    label: '已受理超时告警',
    hint: 'ACCEPTED 状态持续时间超过该值时告警。',
    unit: '秒',
    min: 60,
    max: 86_400,
    step: '1',
    defaultValue: 900,
  },
  {
    key: 'integrity_fail_warn',
    group: 'integrity',
    label: '完整性失败告警',
    hint: '完整性检查发现问题数超过该值时告警。',
    unit: '项',
    min: 0,
    max: 1_000,
    step: '1',
    defaultValue: 1,
  },
];

const FIELD_KEYS = THRESHOLD_FIELDS.map((field) => field.key);

const thresholdFormSchema = z.object(
  Object.fromEntries(
    THRESHOLD_FIELDS.map((field) => [
      field.key,
      z
        .number()
        .min(field.min, copy.fieldMin(field.min))
        .max(field.max, copy.fieldMax(field.max)),
    ]),
  ),
) as z.ZodObject<Record<string, z.ZodNumber>>;

const SLOW_QUERY_WARN_MS = 500;

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function defaultValues(): Record<string, string> {
  const result: Record<string, string> = {};
  for (const field of THRESHOLD_FIELDS) result[field.key] = String(field.defaultValue);
  return result;
}

function coerceNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function readValue(raw: Record<string, unknown>, field: ThresholdField): number {
  const direct = coerceNumber(raw[field.key]);
  if (direct !== null) return direct;
  const group = asRecord(raw[field.group]);
  const nested = coerceNumber(group?.[field.key]);
  if (nested !== null) return nested;
  return field.defaultValue;
}

function hydrateValues(raw: Record<string, unknown>): Record<string, string> {
  const result: Record<string, string> = {};
  for (const field of THRESHOLD_FIELDS) result[field.key] = String(readValue(raw, field));
  return result;
}

function httpTone(status: number | null): BadgeTone {
  if (status === null) return 'danger';
  if (status < 300) return 'ok';
  if (status < 400) return 'neutral';
  if (status < 500) return 'warn';
  return 'danger';
}

function SlowQueriesCard() {
  const [page, setPage] = useState(1);
  const query = useSlowQueries({ page, page_size: 25 });
  const rows = query.data?.items ?? [];

  return (
    <Card className="overflow-hidden">
      <CardHeader
        eyebrow="DIAGNOSTICS"
        title={copy.slowQueries}
        description={copy.slowQueriesHint}
        actions={<FreshnessBadge freshness={query.data?.freshness} tier="T1" />}
      />
      <div className="overflow-x-auto">
        {query.isPending ? (
          <div className="p-4">
            <SkeletonRows rows={5} />
          </div>
        ) : query.isError ? (
          <EmptyState
            icon={<AlertTriangle size={15} strokeWidth={1.7} />}
            title={copy.slowLoadFailed}
            description={errorText(query.error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => void query.refetch()}>
                {copy.retry}
              </Button>
            }
          />
        ) : rows.length === 0 ? (
          <EmptyState compact title={copy.noSlowQueries} description={copy.diagnosticsNote} />
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>{copy.queryTime}</th>
                <th>{copy.tier}</th>
                <th>{copy.statement}</th>
                <th className="text-right">{copy.duration}</th>
                <th className="text-right">{copy.rowCount}</th>
                <th>{copy.endpoint}</th>
                <th>{copy.requestId}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row: SlowQueryRow) => (
                <tr key={row.id}>
                  <td>
                    <span className="mono whitespace-nowrap text-[10px] text-muted">
                      {formatDateTime(row.created_at, { includeZone: true })}
                    </span>
                  </td>
                  <td>
                    <Badge tone="neutral" size="sm" mono>
                      {row.tier}
                    </Badge>
                  </td>
                  <td>
                    <span className="mono block max-w-[240px] truncate text-[10.5px] text-ink" title={row.statement_name}>
                      {row.statement_name}
                    </span>
                  </td>
                  <td className="text-right">
                    <span
                      className={cn(
                        'mono tnum',
                        row.duration_ms > SLOW_QUERY_WARN_MS ? 'text-warn-ink' : 'text-muted',
                      )}
                    >
                      {formatDurationMs(row.duration_ms)}
                    </span>
                  </td>
                  <td className="tnum text-right">{formatInteger(row.row_count)}</td>
                  <td>
                    <span className="mono block max-w-[180px] truncate text-[10px] text-faint" title={row.endpoint ?? undefined}>
                      {row.endpoint ?? '—'}
                    </span>
                  </td>
                  <td>
                    <span className="mono block max-w-[130px] truncate text-[9.5px] text-faint" title={row.request_id}>
                      {row.request_id}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="border-t border-line px-4">
        <Pagination
          page={page}
          pageSize={25}
          total={query.data?.total ?? 0}
          hasNext={query.data?.has_next}
          onPageChange={setPage}
          className="px-0"
        />
      </div>
    </Card>
  );
}

function UpstreamCallsCard() {
  const [page, setPage] = useState(1);
  const query = useUpstreamCalls({ page, page_size: 25 });
  const rows = query.data?.items ?? [];

  return (
    <Card className="overflow-hidden">
      <CardHeader
        eyebrow="DIAGNOSTICS"
        title={copy.upstreamCalls}
        description={copy.upstreamCallsHint}
        actions={<FreshnessBadge freshness={query.data?.freshness} tier="T1" />}
      />
      <div className="overflow-x-auto">
        {query.isPending ? (
          <div className="p-4">
            <SkeletonRows rows={5} />
          </div>
        ) : query.isError ? (
          <EmptyState
            icon={<AlertTriangle size={15} strokeWidth={1.7} />}
            title={copy.upstreamLoadFailed}
            description={errorText(query.error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => void query.refetch()}>
                {copy.retry}
              </Button>
            }
          />
        ) : rows.length === 0 ? (
          <EmptyState compact title={copy.noUpstreamCalls} description={copy.diagnosticsNote} />
        ) : (
          <table className="data-table">
            <thead>
              <tr>
                <th>{copy.queryTime}</th>
                <th className="text-right">{copy.target}</th>
                <th>{copy.method}</th>
                <th>{copy.path}</th>
                <th>{copy.status}</th>
                <th className="text-right">{copy.duration}</th>
                <th>{copy.serviceRequestId}</th>
                <th>{copy.error}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row: UpstreamCallRow) => (
                <tr key={row.id}>
                  <td>
                    <span className="mono whitespace-nowrap text-[10px] text-muted">
                      {formatDateTime(row.created_at, { includeZone: true })}
                    </span>
                  </td>
                  <td className="tnum text-right">{row.target_id ?? '—'}</td>
                  <td>
                    <Badge tone="accent" size="sm" mono>
                      {row.method}
                    </Badge>
                  </td>
                  <td>
                    <span className="mono block max-w-[240px] truncate text-[10.5px] text-ink" title={row.path}>
                      {row.path}
                    </span>
                  </td>
                  <td>
                    <Badge tone={httpTone(row.http_status)} size="sm" mono>
                      {row.http_status ?? '—'}
                    </Badge>
                  </td>
                  <td className="tnum text-right">{formatDurationMs(row.duration_ms)}</td>
                  <td>
                    <span className="mono block max-w-[130px] truncate text-[9.5px] text-faint" title={row.service_request_id ?? undefined}>
                      {row.service_request_id ?? '—'}
                    </span>
                  </td>
                  <td>
                    <span className="block max-w-[200px] truncate text-[10px] text-danger-ink" title={row.error ?? undefined}>
                      {row.error ?? '—'}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="border-t border-line px-4">
        <Pagination
          page={page}
          pageSize={25}
          total={query.data?.total ?? 0}
          hasNext={query.data?.has_next}
          onPageChange={setPage}
          className="px-0"
        />
      </div>
    </Card>
  );
}

export default function ThresholdsPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const { value: filters, setValue: setFilters } = useUrlFilters(thresholdsSchema);
  const thresholds = useThresholds({ tier: 'T3' });
  const updateThresholds = useUpdateThresholds();
  const demoReset = useDemoReset();

  const [values, setValues] = useState<Record<string, string>>(defaultValues);
  const [initialValues, setInitialValues] = useState<Record<string, string>>(defaultValues);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [demoOpen, setDemoOpen] = useState(false);
  const [demoError, setDemoError] = useState<string | null>(null);
  const stampRef = useRef<string | null>(null);

  const raw = thresholds.data?.thresholds ?? {};
  const nested = useMemo(
    () => GROUPS.some((group) => asRecord(raw[group.id]) !== null),
    [raw],
  );
  const unknownKeys = useMemo(
    () =>
      Object.keys(raw).filter(
        (key) => !FIELD_KEYS.includes(key) && !GROUPS.some((group) => group.id === key),
      ),
    [raw],
  );

  useEffect(() => {
    if (!thresholds.data) return;
    const stamp = thresholds.data.updated_at ?? 'none';
    if (stampRef.current === stamp) return;
    stampRef.current = stamp;
    const next = hydrateValues(thresholds.data.thresholds);
    setValues(next);
    setInitialValues(next);
    setFieldErrors({});
  }, [thresholds.data]);

  const dirty = useMemo(
    () => JSON.stringify(values) !== JSON.stringify(initialValues),
    [values, initialValues],
  );

  const updateValue = (key: string, value: string) => {
    setValues((previous) => ({ ...previous, [key]: value }));
    setFieldErrors((previous) => {
      if (!previous[key]) return previous;
      const next = { ...previous };
      delete next[key];
      return next;
    });
  };

  const save = () => {
    const candidate: Record<string, number> = {};
    const parseErrors: Record<string, string> = {};
    for (const field of THRESHOLD_FIELDS) {
      const text = values[field.key]?.trim() ?? '';
      const parsed = Number(text);
      if (text === '' || !Number.isFinite(parsed)) {
        parseErrors[field.key] = copy.invalidNumber;
        continue;
      }
      candidate[field.key] = parsed;
    }
    if (Object.keys(parseErrors).length > 0) {
      setFieldErrors(parseErrors);
      return;
    }
    if (candidate.worker_dead_s <= candidate.worker_silent_s) {
      setFieldErrors({ worker_dead_s: copy.deadMustExceedSilent });
      return;
    }
    const parsed = thresholdFormSchema.safeParse(candidate);
    if (!parsed.success) {
      const errors: Record<string, string> = {};
      for (const issue of parsed.error.issues) {
        const key = String(issue.path[0] ?? '');
        if (key && !errors[key]) errors[key] = issue.message;
      }
      setFieldErrors(errors);
      return;
    }
    setFieldErrors({});

    const numbers = parsed.data as Record<string, number>;
    const body: Record<string, unknown> = { ...raw };
    if (nested) {
      for (const group of GROUPS) {
        const groupRecord = asRecord(raw[group.id]);
        if (!groupRecord) continue;
        const nextGroup: Record<string, unknown> = { ...groupRecord };
        for (const field of THRESHOLD_FIELDS) {
          if (field.group === group.id) nextGroup[field.key] = numbers[field.key];
        }
        body[group.id] = nextGroup;
      }
    } else {
      for (const field of THRESHOLD_FIELDS) body[field.key] = numbers[field.key];
    }

    updateThresholds.mutate(body, {
      onSuccess: (result) => {
        const next = hydrateValues(result.thresholds);
        setValues(next);
        setInitialValues(next);
        toast({ title: copy.saved, variant: 'success' });
      },
      onError: (error) => {
        toast({ title: copy.saveFailed, description: errorText(error), variant: 'error' });
      },
    });
  };

  const resetToSaved = () => {
    setValues(initialValues);
    setFieldErrors({});
  };

  const confirmDemoReset = () => {
    setDemoError(null);
    demoReset.mutate(undefined, {
      onSuccess: () => {
        toast({ title: copy.demoDone, variant: 'success' });
        setDemoOpen(false);
      },
      onError: (error) => setDemoError(errorText(error)),
    });
  };

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.thresholds.title}</h1>
          <p className="page-desc">{zh.pages.thresholds.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Badge tone="accent" dot mono>
            ADMIN · SETTINGS
          </Badge>
        </div>
      </div>

      <Tabs
        value={filters.tab}
        onValueChange={(value) => setFilters({ tab: value as typeof filters.tab })}
      >
        <TabsList className="px-1">
          <TabsTrigger value="thresholds">{copy.thresholdsTab}</TabsTrigger>
          <TabsTrigger value="diagnostics">{copy.diagnosticsTab}</TabsTrigger>
        </TabsList>

        <TabsContent value="thresholds" className="mt-4">
          {thresholds.isPending ? (
            <div className="grid gap-4 xl:grid-cols-2">
              {Array.from({ length: 4 }, (_, index) => (
                <Card key={index}>
                  <div className="p-4">
                    <SkeletonRows rows={3} />
                  </div>
                </Card>
              ))}
            </div>
          ) : thresholds.isError ? (
            <Card>
              <EmptyState
                icon={<AlertTriangle size={15} strokeWidth={1.7} />}
                title={copy.loadFailed}
                description={errorText(thresholds.error)}
                action={
                  <Button variant="secondary" size="sm" onClick={() => void thresholds.refetch()}>
                    {copy.retry}
                  </Button>
                }
              />
            </Card>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-3">
                <span className="inline-flex items-center gap-1.5 text-[10px] text-faint">
                  <SlidersHorizontal size={11} strokeWidth={1.8} />
                  {copy.thresholdsDescription}
                </span>
                <Badge tone={dirty ? 'warn' : 'muted'} dot>
                  {dirty ? copy.unsaved : copy.synced}
                </Badge>
                {thresholds.data?.updated_at && (
                  <span className="ml-auto text-[10px] text-faint">
                    {copy.updatedAt}{' '}
                    <span className="mono text-muted">
                      {formatDateTime(thresholds.data.updated_at, { includeZone: true })}
                    </span>
                    {thresholds.data.updated_by !== null &&
                      thresholds.data.updated_by !== undefined && (
                        <span className="mono ml-2">#{thresholds.data.updated_by}</span>
                      )}
                  </span>
                )}
              </div>

              <div className="grid gap-4 xl:grid-cols-2">
                {GROUPS.map((group) => {
                  const fields = THRESHOLD_FIELDS.filter((field) => field.group === group.id);
                  if (fields.length === 0) return null;
                  return (
                    <Card key={group.id} className="overflow-hidden">
                      <CardHeader
                        eyebrow={group.id.toUpperCase()}
                        title={group.label}
                        description={group.description}
                      />
                      <CardContent className="grid gap-3 sm:grid-cols-2">
                        {fields.map((field) => (
                          <Input
                            key={field.key}
                            label={
                              <span className="inline-flex items-center gap-1.5">
                                {field.label}
                                <span className="mono text-[9px] text-faint">{field.unit}</span>
                              </span>
                            }
                            type="number"
                            inputMode="decimal"
                            step={field.step}
                            min={field.min}
                            max={field.max}
                            value={values[field.key] ?? ''}
                            onChange={(event) => updateValue(field.key, event.target.value)}
                            error={fieldErrors[field.key]}
                            hint={field.hint}
                            mono
                          />
                        ))}
                      </CardContent>
                    </Card>
                  );
                })}
              </div>

              {(unknownKeys.length > 0 || nested) && (
                <div className="rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_42%,transparent)] px-3 py-2">
                  <div className="flex items-start gap-2 text-[10px] leading-relaxed text-faint">
                    <Info size={11} strokeWidth={1.8} className="mt-0.5 shrink-0" />
                    <span>
                      {nested && copy.nestedNote}
                      {nested && unknownKeys.length > 0 && ' '}
                      {unknownKeys.length > 0 && copy.unknownKeys(unknownKeys.length)}
                    </span>
                  </div>
                  {unknownKeys.length > 0 && (
                    <details className="group mt-1.5">
                      <summary className="cursor-pointer list-none text-[10px] text-muted transition-colors hover:text-ink [&::-webkit-details-marker]:hidden">
                        查看保留的配置键
                      </summary>
                      <pre className="panel-inset mono mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap break-words p-2 text-[10px] leading-relaxed text-muted">
                        {JSON.stringify(
                          Object.fromEntries(unknownKeys.map((key) => [key, raw[key]])),
                          null,
                          2,
                        )}
                      </pre>
                    </details>
                  )}
                </div>
              )}

              <div className="sticky bottom-3 z-10">
                <Card className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                  <div className="flex items-center gap-2 text-[10px] text-faint">
                    <Timer size={11} strokeWidth={1.8} />
                    {copy.thresholdsDescription}
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      leadingIcon={<RotateCcw size={11} strokeWidth={1.9} />}
                      disabled={!dirty || updateThresholds.isPending}
                      onClick={resetToSaved}
                    >
                      {copy.resetToSaved}
                    </Button>
                    <Button
                      variant="primary"
                      loading={updateThresholds.isPending}
                      disabled={!dirty}
                      leadingIcon={
                        updateThresholds.isPending ? undefined : <Save size={13} strokeWidth={1.9} />
                      }
                      onClick={save}
                    >
                      {updateThresholds.isPending ? copy.saving : copy.save}
                    </Button>
                  </div>
                </Card>
              </div>
            </div>
          )}
        </TabsContent>

        <TabsContent value="diagnostics" className="mt-4" keepMounted={false}>
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="eyebrow">{copy.diagnosticsTitle}</div>
                <p className="mt-1 text-[11px] text-muted">{copy.diagnosticsDescription}</p>
              </div>
              <span className="inline-flex items-center gap-1.5 text-[10px] text-faint">
                <Activity size={11} strokeWidth={1.8} />
                {copy.diagnosticsNote}
              </span>
            </div>
            <SlowQueriesCard />
            <UpstreamCallsCard />
          </div>
        </TabsContent>
      </Tabs>

      {auth.meta?.demo_mode === true && (
        <Card className="mt-4 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5">
            <div className="flex min-w-0 items-start gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-[5px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft text-warn-ink">
                <Database size={16} strokeWidth={1.8} />
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[13px] font-medium text-ink">{copy.demoTitle}</span>
                  <Badge tone="warn" mono size="sm">
                    {copy.demoBadge}
                  </Badge>
                </div>
                <p className="mt-1 max-w-[80ch] text-[11px] leading-relaxed text-muted">
                  {copy.demoDescription}
                </p>
                <p className="mt-0.5 text-[10px] text-faint">{copy.demoModeHint}</p>
              </div>
            </div>
            <Button
              variant="danger"
              leadingIcon={<RotateCcw size={13} strokeWidth={1.9} />}
              onClick={() => {
                setDemoError(null);
                setDemoOpen(true);
              }}
            >
              {copy.demoReset}
            </Button>
          </div>
        </Card>
      )}

      <ConfirmActionDialog
        open={demoOpen}
        onOpenChange={(open) => {
          if (!open && !demoReset.isPending) setDemoOpen(false);
        }}
        title={copy.demoResetTitle}
        description={copy.demoResetDescription}
        liveState={[
          { label: 'mode', value: 'demo_mode = true', mono: true },
          { label: 'scope', value: 'service DB + console read model', mono: true },
        ]}
        consequences={[copy.demoConsequence1, copy.demoConsequence2, copy.demoConsequence3]}
        confirmLabel={copy.demoConfirm}
        destructive
        typedConfirmation={copy.demoType}
        isPending={demoReset.isPending}
        error={demoError}
        onConfirm={confirmDemoReset}
      />
    </div>
  );
}
