import { useId, useMemo, useState } from 'react';
import { z } from 'zod';
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  Cpu,
  Database,
  Globe,
  HardDrive,
  Info,
  Network,
  Pencil,
  Plus,
  RefreshCw,
  Server,
  Settings,
  ShieldAlert,
  Trash2,
  Users,
} from 'lucide-react';
import type { HealthSnapshot, InstanceHealth, KnownIssue } from '@/api/types';
import {
  useCheckAllInstances,
  useCheckInstance,
  useCreateInstance,
  useDeleteInstance,
  useInstanceHistory,
  useInstances,
  useUpdateInstance,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import {
  formatDateTime,
} from '@/lib/time';
import { formatDurationMs, formatInteger, formatPercent } from '@/lib/format';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { ConfirmActionDialog } from '@/components/overlays/ConfirmActionDialog';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';
import { Sparkline } from '@/components/charts/Sparkline';

const copy = {
  eyebrow: 'ADMIN · 实例健康',
  add: '添加实例',
  addTitle: '添加实例',
  editTitle: '编辑实例',
  check: '立即检测',
  checking: '检测中…',
  edit: '编辑',
  enable: '启用',
  disable: '停用',
  delete: '删除',
  history: '健康历史',
  hideHistory: '收起历史',
  historyTitle: '健康历史 · 24h',
  response: '响应',
  http: 'HTTP',
  checkedAt: '检测于',
  lastChecked: '最近检测',
  targetId: 'target_id',
  version: '版本',
  environment: '环境',
  enabled: '已启用',
  disabled: '已停用',
  knownIssue: '已知误报',
  knownIssueNote: '服务使用 MYSQL_* 拆分配置时该检查可能误报',
  knownIssuesTitle: '已知误报标注',
  checkError: '检测错误',
  summaryTotal: '实例总数',
  summaryHealthy: '正常',
  summaryWarning: '告警',
  summaryUnhealthy: '异常',
  summaryUnreachable: '不可达',
  checksPassed: '检查项',
  noTargets: '尚未配置实例',
  noTargetsHint: '添加受信任的 sqlfluff-service 地址以开始健康巡检。',
  noTargetsAdmin: '添加实例',
  loadFailed: '实例列表加载失败',
  retry: '重试',
  formName: '实例名称',
  formNamePlaceholder: '如 prod-a',
  formUrl: '服务地址',
  formUrlPlaceholder: 'http://10.20.30.40:8000',
  formTls: '校验 TLS 证书',
  formTlsHint: '关闭后不验证上游证书，仅限受控内网使用。',
  formEnabled: '启用巡检',
  formEnabledHint: '停用后不再执行健康检查，但保留历史快照。',
  formCa: 'CA 证书路径',
  formCaPlaceholder: '/etc/ssl/certs/internal-ca.pem',
  formCaHint: '可选；留空使用系统信任库。',
  formEditTlsNote: 'TLS 校验与 CA 路径不会在健康响应中回显；本次编辑保持原值。',
  ssrfHint:
    '支持内网 IP、域名或容器名，例如 http://10.20.30.40:8000（末尾 / 或 /api/v1 会自动规范化）。',
  allCheck: '全部巡检',
  checkingAll: '巡检中…',
  allCheckDone: '全部巡检完成',
  allCheckPartial: '全部巡检完成（部分失败）',
  allCheckFailed: '全部巡检失败',
  noEnabled: '没有已启用的实例',
  enabledSummary: (n: number) => `将巡检 ${n} 个已启用实例`,
  knownIssueChip: 'MYSQL_* 拆分配置',
  knownIssueHealthy: '已识别 MYSQL_* 拆分配置：数据库连接正常，该项按「正常」处理。',
  save: '保存',
  saving: '保存中…',
  cancel: '取消',
  nameRequired: '请输入实例名称。',
  nameTooLong: '名称最多 80 个字符。',
  urlRequired: '请输入服务地址。',
  urlInvalid: '请输入 http(s) 绝对地址。',
  caTooLong: '路径最多 512 个字符。',
  createFailed: '创建实例失败',
  updateFailed: '更新实例失败',
  created: '实例已创建',
  updated: '实例已更新',
  checkDone: '检测完成',
  checkFailed: '检测失败',
  toggledOn: '实例已启用',
  toggledOff: '实例已停用',
  toggleFailed: '切换实例状态失败',
  deleteTitle: (name: string) => `删除实例「${name}」`,
  deleteDescription: '删除后该实例不再参与健康巡检；历史快照会保留。',
  deleteConsequence1: '从实例健康矩阵与状态带中移除该目标。',
  deleteConsequence2: '不会删除上游服务本身或其数据。',
  deleteConsequence3: '历史健康快照仍可按 target_id 追溯。',
  deleteConfirm: '删除实例',
  deleted: '实例已删除',
  deleteFailed: '删除实例失败',
  historyEmpty: '窗口内无健康快照',
  historyEmptyHint: '健康轮询每 60 秒执行一次；快照保留 7 天。',
  historyFailed: '健康历史加载失败',
  status: '状态',
  latency: '响应时间',
  error: '错误',
  unknown: '未知',
  checkLabels: {
    database: '数据库',
    workers: 'Worker',
    nfs: 'NFS',
    disk_space: '磁盘空间',
    system_resources: '系统资源',
    configuration: '配置',
  } as Record<string, string>,
  operatorOnly: '仅操作员或管理员可触发检测',
  mutationsDisabled: '写操作已被运维开关禁用',
  adminOnly: '仅管理员可编辑实例',
  ssrfBlocked:
    '该地址未被接受：请确认使用 http(s)，并填写可从控制台容器访问的内网 IP、域名或容器名。',
  validationFailed: '目标校验失败，请检查地址与字段格式。',
  totalChecks: (passed: number, total: number) => `${formatInteger(passed)} / ${formatInteger(total)}`,
};

const CHECK_KEYS = [
  'database',
  'workers',
  'nfs',
  'disk_space',
  'system_resources',
  'configuration',
] as const;

const CHECK_ICONS = {
  database: Database,
  workers: Users,
  nfs: Network,
  disk_space: HardDrive,
  system_resources: Cpu,
  configuration: Settings,
} as const;

const targetSchema = z.object({
  name: z.string().trim().min(1, copy.nameRequired).max(80, copy.nameTooLong),
  base_url: z
    .string()
    .trim()
    .min(1, copy.urlRequired)
    .max(512, '地址最多 512 个字符。')
    .refine((value) => {
      try {
        const url = new URL(value);
        return url.protocol === 'http:' || url.protocol === 'https:';
      } catch {
        return false;
      }
    }, copy.urlInvalid),
  enabled: z.boolean(),
  tls_verify: z.boolean(),
  ca_bundle_path: z.string().trim().max(512, copy.caTooLong).optional(),
});

type TargetForm = {
  name: string;
  base_url: string;
  enabled: boolean;
  tls_verify: boolean;
  ca_bundle_path: string;
};

type DialogState =
  | { mode: 'create' }
  | { mode: 'edit'; instance: InstanceHealth }
  | null;

const EMPTY_FORM: TargetForm = {
  name: '',
  base_url: '',
  enabled: true,
  tls_verify: true,
  ca_bundle_path: '',
};

function statusLabel(status: string | null | undefined): string {
  if (!status) return copy.unknown;
  const known = zh.instanceStatus[status as keyof typeof zh.instanceStatus];
  if (known) return known;
  if (status === 'unknown') return copy.unknown;
  return status;
}

function statusTone(status: string | null | undefined): BadgeTone {
  if (status === 'healthy') return 'ok';
  if (status === 'warning') return 'warn';
  if (status === 'unhealthy') return 'danger';
  if (status === 'unreachable') return 'danger';
  return 'muted';
}

function statusColor(status: string | null | undefined): string {
  if (status === 'healthy') return 'var(--ok)';
  if (status === 'warning') return 'var(--warn)';
  if (status === 'unhealthy') return 'var(--danger)';
  if (status === 'unreachable') return 'var(--danger)';
  return 'var(--text-faint)';
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function textValue(value: unknown): string | null {
  if (typeof value === 'string' && value.trim()) return value.trim();
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return null;
}

function checkStatus(value: unknown): string | null {
  const record = asRecord(value);
  if (!record) return null;
  return typeof record.status === 'string' ? record.status : null;
}

function checkDetail(key: string, value: unknown): string {
  const record = asRecord(value);
  if (!record) return copy.unknown;
  const message = textValue(record.message);

  if (key === 'workers') {
    const workers = record.workers;
    if (Array.isArray(workers)) return `${formatInteger(workers.length)} 个活跃 Worker`;
    return message ?? copy.unknown;
  }
  if (key === 'disk_space') {
    const usage = typeof record.usage_percent === 'number' ? record.usage_percent : null;
    if (usage !== null) return `占用 ${formatPercent(usage)}`;
    return message ?? copy.unknown;
  }
  if (key === 'system_resources') {
    const cpu = typeof record.cpu_usage_percent === 'number' ? record.cpu_usage_percent : null;
    const memory =
      typeof record.memory_usage_percent === 'number' ? record.memory_usage_percent : null;
    if (cpu !== null || memory !== null) {
      return `CPU ${formatPercent(cpu)} · 内存 ${formatPercent(memory)}`;
    }
    return message ?? copy.unknown;
  }
  if (key === 'nfs') {
    return textValue(record.path) ?? message ?? copy.unknown;
  }
  if (key === 'configuration') {
    const environment = textValue(record.environment);
    return environment ? `环境 ${environment}` : message ?? copy.unknown;
  }
  return message ?? copy.unknown;
}

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function targetErrorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    if (error.code === 'TARGET_BLOCKED') {
      const detail = error.message && error.message !== 'TARGET_BLOCKED' ? error.message : '';
      return detail ? `${copy.ssrfBlocked} 服务端反馈：${detail}` : copy.ssrfBlocked;
    }
    if (error.code === 'VALIDATION_ERROR') return error.message || copy.validationFailed;
    return errorText(error);
  }
  return errorText(error);
}

function CheckCell({
  checkKey,
  value,
  knownIssue,
}: {
  checkKey: string;
  value: unknown;
  knownIssue?: KnownIssue;
}) {
  const status = checkStatus(value);
  const Icon = CHECK_ICONS[checkKey as keyof typeof CHECK_ICONS] ?? Activity;
  const detail = checkDetail(checkKey, value);
  const annotated = Boolean(knownIssue);
  // The backend heals the MYSQL_* split-config false positive to `healthy`;
  // present it as a calm info chip rather than a warning block.
  const healed = annotated && status === 'healthy';

  return (
    <div
      className={cn(
        'min-w-0 bg-panel px-3 py-2.5',
        healed && 'bg-[color-mix(in_srgb,var(--ok)_6%,var(--panel))]',
        annotated && !healed && 'bg-[color-mix(in_srgb,var(--warn)_7%,var(--panel))]',
      )}
      title={healed ? copy.knownIssueHealthy : annotated ? knownIssue?.note : detail}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex min-w-0 items-center gap-1.5 text-[10px] text-faint">
          <Icon size={10} strokeWidth={1.8} aria-hidden="true" />
          <span className="truncate">{copy.checkLabels[checkKey] ?? checkKey}</span>
        </span>
        <span
          aria-hidden="true"
          className="size-[6px] shrink-0 rounded-full"
          style={{ backgroundColor: statusColor(status) }}
        />
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        <span
          className={cn(
            'text-[10.5px] font-medium',
            healed ? 'text-ok-ink' : 'text-ink',
          )}
        >
          {statusLabel(status)}
        </span>
        {healed ? (
          <Badge
            tone="neutral"
            size="sm"
            icon={<Info size={9} strokeWidth={1.9} />}
            title={copy.knownIssueHealthy}
          >
            {copy.knownIssueChip}
          </Badge>
        ) : annotated ? (
          <Badge tone="warn" size="sm">
            {copy.knownIssue}
          </Badge>
        ) : null}
      </div>
      <div className="mt-0.5 truncate text-[10px] text-muted" title={detail}>
        {detail}
      </div>
    </div>
  );
}

function InstanceHistoryPanel({ targetId }: { targetId: number }) {
  const history = useInstanceHistory(targetId, '24h');
  const items = useMemo(
    () =>
      [...(history.data?.items ?? [])].sort((a, b) =>
        String(b.checked_at).localeCompare(String(a.checked_at)),
      ),
    [history.data?.items],
  );
  const timeline = items.slice(0, 240).reverse();
  const spark = items
    .slice(0, 60)
    .map((item) => item.response_ms)
    .reverse();

  return (
    <div className="border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_28%,transparent)] px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="eyebrow">{copy.historyTitle}</div>
        <FreshnessBadge freshness={history.data?.freshness} tier="T1" />
      </div>

      {history.isPending ? (
        <div className="mt-3">
          <SkeletonRows rows={3} />
        </div>
      ) : history.isError ? (
        <div className="mt-2 flex items-center justify-between gap-3 text-[10.5px] text-danger-ink">
          <span>{copy.historyFailed} · {errorText(history.error)}</span>
          <Button variant="secondary" size="sm" onClick={() => void history.refetch()}>
            {copy.retry}
          </Button>
        </div>
      ) : items.length === 0 ? (
        <EmptyState compact title={copy.historyEmpty} description={copy.historyEmptyHint} />
      ) : (
        <>
          <div className="mt-2 flex h-6 items-stretch gap-px overflow-hidden rounded-[2px]" aria-label={copy.historyTitle}>
            {timeline.map((snapshot, index) => (
              <span
                key={`${snapshot.checked_at}-${index}`}
                className="min-w-[2px] flex-1"
                title={`${formatDateTime(snapshot.checked_at, { includeZone: true })} · ${statusLabel(snapshot.overall_status)} · ${formatDurationMs(snapshot.response_ms)}`}
                style={{ backgroundColor: statusColor(snapshot.overall_status) }}
              />
            ))}
          </div>

          <div className="mt-3 grid gap-3 xl:grid-cols-[minmax(0,1fr)_220px]">
            <div className="max-h-[210px] overflow-auto rounded-[4px] border border-line">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{copy.checkedAt}</th>
                    <th>{copy.status}</th>
                    <th className="text-right">{copy.latency}</th>
                    <th className="text-right">{copy.http}</th>
                    <th>{copy.error}</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((snapshot: HealthSnapshot, index) => (
                    <tr key={`${snapshot.checked_at}-${index}`}>
                      <td>
                        <span className="mono whitespace-nowrap text-[10px] text-muted">
                          {formatDateTime(snapshot.checked_at, { includeZone: true })}
                        </span>
                      </td>
                      <td>
                        <Badge tone={statusTone(snapshot.overall_status)} size="sm" dot>
                          {statusLabel(snapshot.overall_status)}
                        </Badge>
                      </td>
                      <td className="tnum text-right">{formatDurationMs(snapshot.response_ms)}</td>
                      <td className="tnum text-right">{snapshot.http_status ?? '—'}</td>
                      <td>
                        <span className="block max-w-[220px] truncate text-[10px] text-faint" title={snapshot.error ?? undefined}>
                          {snapshot.error ?? '—'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="panel-inset p-2.5">
              <div className="eyebrow">响应时间趋势</div>
              <div className="mt-2">
                <Sparkline data={spark} height={58} color="var(--accent)" />
              </div>
              <div className="mt-1.5 flex items-center justify-between text-[9.5px] text-faint">
                <span>旧</span>
                <span className="mono">{formatInteger(items.length)} 个快照</span>
                <span>新</span>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export default function InstancesPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const instances = useInstances();
  const checkMutation = useCheckInstance();
  const checkAllMutation = useCheckAllInstances();
  const updateMutation = useUpdateInstance();
  const deleteMutation = useDeleteInstance();
  const createMutation = useCreateInstance();

  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [dialog, setDialog] = useState<DialogState>(null);
  const [form, setForm] = useState<TargetForm>(EMPTY_FORM);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<keyof TargetForm, string>>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<InstanceHealth | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const titleId = useId();

  const canCheck = auth.hasRole('operator') && (auth.meta?.mutations_enabled ?? true);
  const canAdmin = auth.hasPermission('admin.instances');
  const checkBlockedReason =
    !auth.hasRole('operator')
      ? copy.operatorOnly
      : auth.meta?.mutations_enabled === false
        ? copy.mutationsDisabled
        : undefined;

  const items = instances.data?.items ?? [];
  const enabledCount = items.filter((item) => item.enabled).length;
  const counts = useMemo(
    () => ({
      healthy: items.filter((item) => item.overall_status === 'healthy').length,
      warning: items.filter((item) => item.overall_status === 'warning').length,
      unhealthy: items.filter((item) => item.overall_status === 'unhealthy').length,
      unreachable: items.filter((item) => item.overall_status === 'unreachable').length,
    }),
    [items],
  );

  const openCreate = () => {
    setDialog({ mode: 'create' });
    setForm(EMPTY_FORM);
    setFieldErrors({});
    setServerError(null);
  };

  const openEdit = (instance: InstanceHealth) => {
    setDialog({ mode: 'edit', instance });
    setForm({
      name: instance.name,
      base_url: instance.base_url,
      enabled: instance.enabled,
      tls_verify: true,
      ca_bundle_path: '',
    });
    setFieldErrors({});
    setServerError(null);
  };

  const closeDialog = () => {
    if (createMutation.isPending || updateMutation.isPending) return;
    setDialog(null);
    setServerError(null);
  };

  const saveTarget = () => {
    const parsed = targetSchema.safeParse({
      ...form,
      ca_bundle_path: form.ca_bundle_path.trim() || undefined,
    });
    if (!parsed.success) {
      const errors: Partial<Record<keyof TargetForm, string>> = {};
      for (const issue of parsed.error.issues) {
        const key = issue.path[0] as keyof TargetForm;
        if (key && !errors[key]) errors[key] = issue.message;
      }
      setFieldErrors(errors);
      return;
    }
    setFieldErrors({});
    setServerError(null);
    const body = {
      name: parsed.data.name,
      base_url: parsed.data.base_url,
      enabled: parsed.data.enabled,
      tls_verify: parsed.data.tls_verify,
      ca_bundle_path: parsed.data.ca_bundle_path ?? null,
    };

    if (dialog?.mode === 'edit') {
      const id = dialog.instance.target_id;
      updateMutation.mutate(
        {
          id,
          body: {
            name: parsed.data.name,
            base_url: parsed.data.base_url,
            enabled: parsed.data.enabled,
          },
        },
        {
          onSuccess: (health) => {
            toast({
              title: copy.updated,
              description: `${body.name} · ${statusLabel(health.overall_status)} · ${formatDurationMs(health.response_ms)}`,
              variant:
                health.overall_status === 'healthy'
                  ? 'success'
                  : health.overall_status === 'warning'
                    ? 'warning'
                    : 'error',
            });
            setDialog(null);
          },
          onError: (error) => setServerError(targetErrorText(error)),
        },
      );
    } else {
      createMutation.mutate(body, {
        onSuccess: (health) => {
          toast({
            title: copy.created,
            description: `${body.name} · ${statusLabel(health.overall_status)} · ${formatDurationMs(health.response_ms)}`,
            variant:
              health.overall_status === 'healthy'
                ? 'success'
                : health.overall_status === 'warning'
                  ? 'warning'
                  : 'error',
          });
          setDialog(null);
        },
        onError: (error) => setServerError(targetErrorText(error)),
      });
    }
  };

  const runCheck = (instance: InstanceHealth) => {
    checkMutation.mutate(instance.target_id, {
      onSuccess: (health) => {
        const variant =
          health.overall_status === 'healthy'
            ? 'success'
            : health.overall_status === 'warning'
              ? 'warning'
              : 'error';
        toast({
          title: copy.checkDone,
          description: `${instance.name} · ${statusLabel(health.overall_status)} · ${formatDurationMs(health.response_ms)}`,
          variant,
        });
      },
      onError: (error) => {
        toast({
          title: copy.checkFailed,
          description: `${instance.name} · ${errorText(error)}`,
          variant: 'error',
        });
      },
    });
  };

  const runAllChecks = () => {
    const enabled = items.filter((item) => item.enabled);
    if (enabled.length === 0) {
      toast({ title: copy.noEnabled, variant: 'info' });
      return;
    }
    checkAllMutation.mutate(
      { targetIds: enabled.map((item) => item.target_id) },
      {
        onSuccess: (summary) => {
          const healthy = summary.by_status.healthy ?? 0;
          const warning = summary.by_status.warning ?? 0;
          const failing =
            (summary.by_status.unhealthy ?? 0) +
            (summary.by_status.unreachable ?? 0);
          toast({
            title: summary.failed > 0 ? copy.allCheckPartial : copy.allCheckDone,
            description: `${formatInteger(summary.checked)} 个实例 · 正常 ${formatInteger(healthy)} · 告警 ${formatInteger(warning)} · 异常 ${formatInteger(failing)}${
              summary.failed > 0 ? ` · 请求失败 ${formatInteger(summary.failed)}` : ''
            }`,
            variant: summary.failed > 0 || failing > 0 ? 'warning' : 'success',
          });
        },
        onError: (error) =>
          toast({
            title: copy.allCheckFailed,
            description: errorText(error),
            variant: 'error',
          }),
      },
    );
  };

  const toggleTarget = (instance: InstanceHealth) => {
    updateMutation.mutate(
      { id: instance.target_id, body: { enabled: !instance.enabled } },
      {
        onSuccess: () => {
          toast({
            title: instance.enabled ? copy.toggledOff : copy.toggledOn,
            description: instance.name,
            variant: 'success',
          });
        },
        onError: (error) => {
          toast({ title: copy.toggleFailed, description: errorText(error), variant: 'error' });
        },
      },
    );
  };

  const confirmDelete = () => {
    if (!deleting) return;
    setDeleteError(null);
    deleteMutation.mutate(deleting.target_id, {
      onSuccess: () => {
        toast({ title: copy.deleted, description: deleting.name, variant: 'success' });
        setDeleting(null);
      },
      onError: (error) => setDeleteError(targetErrorText(error)),
    });
  };

  const dialogPending = createMutation.isPending || updateMutation.isPending;

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.instances.title}</h1>
          <p className="page-desc">{zh.pages.instances.description}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <FreshnessBadge freshness={instances.data?.freshness} tier="T1" />
          <Button
            variant="secondary"
            size="sm"
            loading={checkAllMutation.isPending}
            disabled={
              !canCheck ||
              enabledCount === 0 ||
              checkMutation.isPending ||
              checkAllMutation.isPending
            }
            title={
              checkBlockedReason ??
              (enabledCount === 0 ? copy.noEnabled : copy.enabledSummary(enabledCount))
            }
            leadingIcon={
              checkAllMutation.isPending ? undefined : <RefreshCw size={12} strokeWidth={1.9} />
            }
            onClick={runAllChecks}
          >
            {checkAllMutation.isPending ? copy.checkingAll : copy.allCheck}
          </Button>
          {canAdmin && (
            <Button
              variant="primary"
              leadingIcon={<Plus size={13} strokeWidth={2} />}
              onClick={openCreate}
            >
              {copy.add}
            </Button>
          )}
        </div>
      </div>

      {instances.isPending ? (
        <div className="space-y-4">
          <Skeleton className="h-[76px] w-full" />
          <Skeleton className="h-[280px] w-full" />
          <Skeleton className="h-[280px] w-full" />
        </div>
      ) : instances.isError ? (
        <Card>
          <EmptyState
            icon={<AlertTriangle size={16} strokeWidth={1.7} />}
            title={copy.loadFailed}
            description={errorText(instances.error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => void instances.refetch()}>
                {copy.retry}
              </Button>
            }
          />
        </Card>
      ) : items.length === 0 ? (
        <Card>
          <EmptyState
            icon={<Server size={16} strokeWidth={1.7} />}
            title={copy.noTargets}
            description={copy.noTargetsHint}
            action={
              canAdmin ? (
                <Button
                  variant="primary"
                  size="sm"
                  leadingIcon={<Plus size={12} strokeWidth={2} />}
                  onClick={openCreate}
                >
                  {copy.noTargetsAdmin}
                </Button>
              ) : undefined
            }
          />
        </Card>
      ) : (
        <div className="space-y-4">
          <Card className="overflow-hidden">
            <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-3 xl:grid-cols-5">
              <div className="bg-panel px-4 py-3">
                <div className="eyebrow">{copy.summaryTotal}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-ink">
                  {formatInteger(items.length)}
                </div>
              </div>
              <div className="bg-panel px-4 py-3">
                <div className="eyebrow">{copy.summaryHealthy}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-ok-ink">
                  {formatInteger(counts.healthy)}
                </div>
              </div>
              <div className="bg-panel px-4 py-3">
                <div className="eyebrow">{copy.summaryWarning}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-warn-ink">
                  {formatInteger(counts.warning)}
                </div>
              </div>
              <div className="bg-panel px-4 py-3">
                <div className="eyebrow">{copy.summaryUnhealthy}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-danger-ink">
                  {formatInteger(counts.unhealthy)}
                </div>
              </div>
              <div className="bg-panel px-4 py-3">
                <div className="eyebrow">{copy.summaryUnreachable}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-danger-ink">
                  {formatInteger(counts.unreachable)}
                </div>
              </div>
            </div>
          </Card>

          {items.map((instance) => {
            const expanded = expandedId === instance.target_id;
            const checks = instance.checks ?? {};
            const knownIssues = instance.known_issues ?? [];
            const isChecking =
              checkMutation.isPending && checkMutation.variables === instance.target_id;
            const isToggling =
              updateMutation.isPending && updateMutation.variables?.id === instance.target_id;
            const passedChecks = CHECK_KEYS.filter(
              (key) => checkStatus(checks[key]) === 'healthy',
            ).length;
            const hasOpenIssues = knownIssues.some(
              (issue) => checkStatus(checks[issue.check]) !== 'healthy',
            );

            return (
              <Card key={instance.target_id} className="relative overflow-hidden">
                <span
                  aria-hidden="true"
                  className="absolute inset-x-0 top-0 h-[2px]"
                  style={{ backgroundColor: statusColor(instance.overall_status) }}
                />
                <div className="flex flex-wrap items-start justify-between gap-3 px-4 pb-3 pt-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-[14px] font-semibold tracking-[-0.005em] text-ink">
                        {instance.name}
                      </h2>
                      <Badge tone={statusTone(instance.overall_status)} dot>
                        {statusLabel(instance.overall_status)}
                      </Badge>
                      <Badge tone={instance.enabled ? 'accent' : 'muted'} size="sm">
                        {instance.enabled ? copy.enabled : copy.disabled}
                      </Badge>
                      {knownIssues.map((issue) => {
                        const healed = checkStatus(checks[issue.check]) === 'healthy';
                        return (
                          <Badge
                            key={`${issue.check}-${issue.note}`}
                            tone={healed ? 'neutral' : 'warn'}
                            size="sm"
                            icon={
                              healed ? (
                                <Info size={9} strokeWidth={1.9} />
                              ) : (
                                <AlertTriangle size={9} strokeWidth={2} />
                              )
                            }
                            title={healed ? copy.knownIssueHealthy : issue.note}
                          >
                            {healed
                              ? copy.knownIssueChip
                              : `${copy.knownIssue} · ${issue.check}`}
                          </Badge>
                        );
                      })}
                    </div>
                    <div className="mono mt-1 max-w-[70ch] truncate text-[10.5px] text-faint" title={instance.base_url}>
                      {instance.base_url}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-faint">
                      <span className="mono">#{instance.target_id}</span>
                      <span>{copy.version} {instance.service_version ?? '—'}</span>
                      <span>{copy.environment} {instance.environment ?? '—'}</span>
                      <span>
                        {copy.checkedAt} {formatDateTime(instance.checked_at, { includeZone: true })}
                      </span>
                      <span className="tnum">
                        {copy.checksPassed} {copy.totalChecks(passedChecks, CHECK_KEYS.length)}
                      </span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="mr-1 text-right">
                      <div className="eyebrow">{copy.response}</div>
                      <div className="mono tnum mt-0.5 text-[14px] text-ink">
                        {formatDurationMs(instance.response_ms)}
                      </div>
                    </div>
                    <div className="mr-1 text-right">
                      <div className="eyebrow">{copy.http}</div>
                      <div
                        className={cn(
                          'mono tnum mt-0.5 text-[12px]',
                          instance.http_status && instance.http_status >= 500
                            ? 'text-danger-ink'
                            : 'text-muted',
                        )}
                      >
                        {instance.http_status ?? '—'}
                      </div>
                    </div>

                    <Button
                      variant="secondary"
                      size="sm"
                      loading={isChecking}
                      disabled={!canCheck || (checkMutation.isPending && !isChecking)}
                      title={checkBlockedReason}
                      leadingIcon={isChecking ? undefined : <RefreshCw size={11} strokeWidth={1.9} />}
                      onClick={() => runCheck(instance)}
                    >
                      {isChecking ? copy.checking : copy.check}
                    </Button>

                    {canAdmin && (
                      <>
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={copy.edit}
                          title={copy.edit}
                          disabled={isToggling}
                          onClick={() => openEdit(instance)}
                        >
                          <Pencil size={12} strokeWidth={1.9} />
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          loading={isToggling}
                          onClick={() => toggleTarget(instance)}
                          title={instance.enabled ? copy.disable : copy.enable}
                        >
                          {instance.enabled ? copy.disable : copy.enable}
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={copy.delete}
                          title={copy.delete}
                          disabled={isToggling}
                          onClick={() => {
                            setDeleteError(null);
                            setDeleting(instance);
                          }}
                        >
                          <Trash2 size={12} strokeWidth={1.9} />
                        </Button>
                      </>
                    )}
                  </div>
                </div>

                {instance.error && (
                  <div className="flex items-start gap-2 border-t border-[color-mix(in_srgb,var(--danger)_24%,transparent)] bg-danger-soft px-4 py-2 text-[10.5px] leading-relaxed text-danger-ink">
                    <ShieldAlert size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                    <span className="min-w-0 break-words">{instance.error}</span>
                  </div>
                )}

                <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-3 xl:grid-cols-6">
                  {CHECK_KEYS.map((key) => (
                    <CheckCell
                      key={key}
                      checkKey={key}
                      value={checks[key]}
                      knownIssue={knownIssues.find((issue) => issue.check === key)}
                    />
                  ))}
                </div>

                {knownIssues.length > 0 && (
                  <div
                    className={cn(
                      'border-t border-line px-4 py-2',
                      hasOpenIssues
                        ? 'bg-warn-soft'
                        : 'bg-[color-mix(in_srgb,var(--ok)_5%,transparent)]',
                    )}
                  >
                    <div
                      className={cn(
                        'eyebrow mb-1',
                        hasOpenIssues ? 'text-warn-ink' : 'text-ok-ink',
                      )}
                    >
                      {hasOpenIssues ? copy.knownIssuesTitle : copy.knownIssueChip}
                    </div>
                    <ul className="space-y-0.5">
                      {knownIssues.map((issue) => {
                        const healed = checkStatus(checks[issue.check]) === 'healthy';
                        return (
                          <li
                            key={`${issue.check}-${issue.note}`}
                            className={cn(
                              'text-[10px] leading-relaxed',
                              healed ? 'text-muted' : 'text-warn-ink',
                            )}
                          >
                            {healed ? (
                              <span className="inline-flex items-start gap-1.5">
                                <Info
                                  size={10}
                                  strokeWidth={1.9}
                                  className="mt-0.5 shrink-0 text-ok-ink"
                                />
                                {copy.knownIssueHealthy}
                              </span>
                            ) : (
                              <>
                                <span className="mono">{issue.check}</span> · {issue.note}
                              </>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}

                <div className="flex items-center justify-between gap-2 border-t border-line px-4 py-2">
                  <span className="inline-flex items-center gap-1.5 text-[10px] text-faint">
                    <Globe size={10} strokeWidth={1.8} />
                    {copy.lastChecked} {formatDateTime(instance.checked_at, { includeZone: true })}
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setExpandedId(expanded ? null : instance.target_id)
                    }
                    trailingIcon={
                      <ChevronDown
                        size={11}
                        strokeWidth={1.9}
                        className={cn('transition-transform duration-[140ms]', expanded && 'rotate-180')}
                      />
                    }
                  >
                    {expanded ? copy.hideHistory : copy.history}
                  </Button>
                </div>

                {expanded && <InstanceHistoryPanel targetId={instance.target_id} />}
              </Card>
            );
          })}
        </div>
      )}

      <Dialog
        open={dialog !== null}
        onOpenChange={(open) => {
          if (!open) closeDialog();
        }}
        labelledBy={titleId}
        closeOnScrim={!dialogPending}
        closeOnEscape={!dialogPending}
        className="max-w-[560px]"
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div>
            <div className="eyebrow">{dialog?.mode === 'edit' ? 'EDIT TARGET' : 'NEW TARGET'}</div>
            <h2 id={titleId} className="mt-1 text-[14px] font-semibold text-ink">
              {dialog?.mode === 'edit' ? copy.editTitle : copy.addTitle}
            </h2>
          </div>
          <Button variant="ghost" size="icon" onClick={closeDialog} aria-label={copy.cancel}>
            <span aria-hidden="true">×</span>
          </Button>
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
          <Input
            label={copy.formName}
            value={form.name}
            onChange={(event) => setForm((previous) => ({ ...previous, name: event.target.value }))}
            placeholder={copy.formNamePlaceholder}
            error={fieldErrors.name}
            autoComplete="off"
          />
          <Input
            label={copy.formUrl}
            value={form.base_url}
            onChange={(event) =>
              setForm((previous) => ({ ...previous, base_url: event.target.value }))
            }
            placeholder={copy.formUrlPlaceholder}
            error={fieldErrors.base_url}
            hint={copy.ssrfHint}
            mono
            autoComplete="off"
            spellCheck={false}
          />
          <Input
            label={copy.formCa}
            value={form.ca_bundle_path}
            onChange={(event) =>
              setForm((previous) => ({ ...previous, ca_bundle_path: event.target.value }))
            }
            placeholder={copy.formCaPlaceholder}
            error={fieldErrors.ca_bundle_path}
            hint={copy.formCaHint}
            mono
            autoComplete="off"
            spellCheck={false}
          />

          <div className="grid gap-2 sm:grid-cols-2">
            <label className="flex items-center justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
              <span>
                <span className="block text-[11.5px] text-ink">{copy.formEnabled}</span>
                <span className="mt-0.5 block text-[10px] text-faint">{copy.formEnabledHint}</span>
              </span>
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(event) =>
                  setForm((previous) => ({ ...previous, enabled: event.target.checked }))
                }
                className="size-4 shrink-0 accent-[var(--accent)]"
              />
            </label>
            {dialog?.mode !== 'edit' && (
              <label className="flex items-center justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
                <span>
                  <span className="block text-[11.5px] text-ink">{copy.formTls}</span>
                  <span className="mt-0.5 block text-[10px] text-faint">{copy.formTlsHint}</span>
                </span>
                <input
                  type="checkbox"
                  checked={form.tls_verify}
                  onChange={(event) =>
                    setForm((previous) => ({ ...previous, tls_verify: event.target.checked }))
                  }
                  className="size-4 shrink-0 accent-[var(--accent)]"
                />
              </label>
            )}
          </div>

          {dialog?.mode === 'edit' && (
            <div className="flex items-start gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_42%,transparent)] px-3 py-2 text-[10px] leading-relaxed text-faint">
              <Info size={11} strokeWidth={1.8} className="mt-0.5 shrink-0" />
              {copy.formEditTlsNote}
            </div>
          )}

          {serverError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
            >
              {serverError}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
          <Button variant="ghost" onClick={closeDialog} disabled={dialogPending}>
            {copy.cancel}
          </Button>
          <Button variant="primary" loading={dialogPending} onClick={saveTarget}>
            {dialogPending ? copy.saving : copy.save}
          </Button>
        </div>
      </Dialog>

      <ConfirmActionDialog
        open={deleting !== null}
        onOpenChange={(open) => {
          if (!open && !deleteMutation.isPending) {
            setDeleting(null);
            setDeleteError(null);
          }
        }}
        title={deleting ? copy.deleteTitle(deleting.name) : copy.delete}
        description={copy.deleteDescription}
        liveState={
          deleting
            ? [
                { label: copy.targetId, value: String(deleting.target_id), mono: true },
                { label: copy.formUrl, value: deleting.base_url, mono: true },
                { label: copy.status, value: statusLabel(deleting.overall_status) },
              ]
            : []
        }
        consequences={[copy.deleteConsequence1, copy.deleteConsequence2, copy.deleteConsequence3]}
        confirmLabel={copy.deleteConfirm}
        destructive
        isPending={deleteMutation.isPending}
        error={deleteError}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
