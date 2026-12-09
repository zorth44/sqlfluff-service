import { useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Boxes,
  CheckCircle2,
  ChevronDown,
  CircleDot,
  Clock3,
  Database,
  DatabaseZap,
  Eye,
  EyeOff,
  FolderTree,
  Gauge,
  Globe,
  Layers,
  ListFilter,
  Pencil,
  PlugZap,
  Plus,
  Power,
  RefreshCw,
  Search,
  Server,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from 'lucide-react';
import { OpsApiError } from '@/api/client';
import {
  SERVICE_STATUS_LABELS,
  serviceStatusColor,
  serviceStatusLabel,
  serviceStatusTone,
  useCreateService,
  useDeleteService,
  useProbeAllServices,
  useProbeService,
  useServiceHistory,
  useServicePlugins,
  useServices,
  useTestService,
  useUpdateService,
  type ServiceItem,
  type ServicePluginFieldSpec,
  type ServicePluginMetadata,
  type ServiceProbe,
  type ServiceProbeStatus,
  type ServiceStatusTone,
  type ServiceTestResponse,
} from '@/api/servicesApi';
import { useAuth } from '@/auth/AuthProvider';
import { Sparkline } from '@/components/charts/Sparkline';
import { ConfirmActionDialog } from '@/components/overlays/ConfirmActionDialog';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { Skeleton, SkeletonRows } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/lib/cn';
import {
  clamp,
  formatBytes,
  formatCompactNumber,
  formatDurationMs,
  formatDurationSec,
  formatInteger,
  formatPercent,
} from '@/lib/format';
import { formatClock, formatDate, formatDateTime } from '@/lib/time';

/* ------------------------------------------------------------------ */
/* Copy                                                                */
/* ------------------------------------------------------------------ */

const copy = {
  eyebrow: 'PLATFORM · EXTENSIBLE SERVICE HUB',
  title: '服务接入中心',
  subtitle:
    '统一接入并巡检 SQL 核验服务、内部 HTTP 微服务与 MySQL 实例；基于标准插件架构，随时扩展新监控类型。',
  probeAll: '全部巡检',
  probingAll: '巡检中…',
  add: '接入新服务',
  refresh: '刷新',
  loadFailed: '服务接入中心加载失败',
  retry: '重试',
  summaryTotal: '已接入服务',
  summaryHealthy: '正常',
  summaryWarning: '告警',
  summaryFailing: '异常或不可达',
  summaryAvailability: '平均 24h 可用率',
  summaryEnabled: (n: number) => `已启用 ${formatInteger(n)} 个`,
  summaryFailingHint: (unhealthy: number, unreachable: number) =>
    `异常 ${formatInteger(unhealthy)} · 不可达 ${formatInteger(unreachable)}`,
  summaryAvailabilityHint: (n: number) =>
    n > 0 ? `基于 ${formatInteger(n)} 个有探测数据的服务` : '暂无可用率数据',
  platformPlugins: (n: number) => `${formatInteger(n)} 种插件`,
  pluginLoading: '插件元数据加载中…',
  pluginLoadFailed: '插件元数据加载失败',
  filterAll: '全部',
  filterLabel: '插件筛选',
  searchPlaceholder: '搜索服务名称、分组或插件…',
  searchAria: '搜索监控服务',
  totalFiltered: (shown: number, total: number) =>
    `${formatInteger(shown)} / ${formatInteger(total)} 个服务`,
  filteredEmpty: '没有匹配的监控服务',
  filteredEmptyHint: '调整搜索关键词，或切换到其他插件筛选。',
  emptyTitle: '尚未接入任何监控服务',
  emptyHint:
    '接入第一个 SQL 核验服务、内部 HTTP 微服务或 MySQL 实例，平台将按巡检间隔自动探测并生成 24h 可用率。',
  emptyCta: '接入第一个服务',
  enabled: '已启用',
  disabled: '已停用',
  pendingProbe: '待探测',
  unknown: '未知',
  availability: '24H 可用率',
  availabilityHint: (n: number) => `${formatInteger(n)} 次探测`,
  latency: '最新延迟',
  latencyHint: '最近一次探测',
  lastProbe: '最近探测',
  neverProbed: '尚未探测',
  pollHint: (n: number) => `巡检 ${formatInteger(n)}s`,
  metricsEmpty: '暂无指标',
  summaryPending: '尚未执行探测',
  probe: '立即巡检',
  probing: '巡检中…',
  history: '探测历史',
  hideHistory: '收起历史',
  edit: '编辑',
  enable: '启用',
  disable: '停用',
  delete: '删除',
  openOverview: '打开核验概览',
  openOverviewTitle: '打开 SQL 核验概览',
  adminOnly: '仅管理员可接入、巡检与编辑服务（admin.instances）',
  mutationsDisabled: '写操作已被运维开关禁用',
  probeBlocked: '仅管理员可触发服务巡检（admin.instances）',
  noEnabled: '没有已启用的服务',
  probeAllTitle: (n: number) => `将巡检 ${formatInteger(n)} 个已启用服务`,
  probeAllDone: '全部巡检完成',
  probeAllPartial: '全部巡检完成（部分失败）',
  probeAllFailed: '全部巡检失败',
  probeDone: '巡检完成',
  probeFailed: '巡检失败',
  toggleDone: '服务状态已更新',
  toggleFailed: '切换服务状态失败',
  deleted: '服务已删除',
  deleteFailed: '删除服务失败',
  lastProbeAll: '最近一次全量巡检',
  platformFoot: '插件驱动 · 配置 Schema 自动渲染 · 指标与历史统一采集',
  createEyebrow: 'NEW MONITORED SERVICE',
  editEyebrow: 'EDIT MONITORED SERVICE',
  createTitle: '接入新服务',
  editTitle: '编辑监控服务',
  pluginSection: '插件类型',
  pluginSectionHint: '选择监控协议；表单、指标与探测逻辑全部由插件元数据驱动。',
  commonSection: '基础信息',
  configSection: '插件配置',
  configSectionHint: '字段来自插件 config_schema，必填项以 * 标记。',
  pluginChangedNote:
    '切换插件会以新插件的默认配置重建表单；保存后旧插件配置将被替换。',
  pluginMissing: (pluginType: string) =>
    `未找到插件「${pluginType}」的元数据，可能已在后端移除；请选择其他已注册插件。`,
  noPlugins: '尚未注册任何插件',
  noPluginsHint: '后端插件目录为空；请检查 backend/app/plugins/registry.py。',
  formName: '服务名称',
  formNamePlaceholder: '如 SQL 核验核心服务',
  formGroup: '分组',
  formGroupPlaceholder: '核心服务 / 基础设施 / 业务系统',
  formGroupHint: '用于服务卡片归类，可直接输入新分组。',
  formDescription: '描述',
  formDescriptionPlaceholder: '说明该服务的用途与负责人（可选）',
  formInterval: '巡检间隔（秒）',
  formIntervalHint: '10 – 86400 秒；后台按该节奏自动探测。',
  formEnabled: '启用巡检',
  formEnabledHint: '停用后不再自动探测，历史快照保留。',
  passwordKeep: '留空保持已保存密码不变',
  passwordStoredHint: '已保存密码不会回显；留空保存时保持原值。',
  test: '测试连通性',
  testing: '测试中…',
  testHint: '使用当前表单值执行一次真实探测，不会保存配置。',
  testPasswordRequired:
    '已保存密码不会回显；测试连通性需要重新输入密码。保存时留空可保持原密码不变。',
  testFailed: '连通性测试失败',
  testNoPlugin: '请先选择插件类型。',
  testMetrics: '指标预览',
  save: '保存',
  saving: '保存中…',
  cancel: '取消',
  close: '关闭',
  footerNote: '保存后会立即执行一次探测并写入历史快照。',
  nameRequired: '请输入服务名称。',
  nameTooLong: '服务名称最多 255 个字符。',
  groupRequired: '请输入分组名称。',
  groupTooLong: '分组名称最多 100 个字符。',
  descTooLong: '描述最多 1000 个字符。',
  intervalInvalid: '巡检间隔需为 10–86400 的整数。',
  configInvalid: '请检查插件配置字段。',
  requiredField: (label: string) => `${label}为必填项`,
  numberField: (label: string) => `${label}必须是数字`,
  integerField: (label: string) => `${label}必须是整数`,
  selectField: (label: string) => `${label}取值无效`,
  createDone: '服务已接入',
  updateDone: '服务已更新',
  createFailed: '接入服务失败',
  updateFailed: '保存服务失败',
  historyEyebrow: 'PROBE HISTORY · 24H',
  historyFailed: '探测历史加载失败',
  historyEmpty: '窗口内暂无探测快照',
  historyEmptyHint: '后台每隔 60 秒巡检到期服务；探测成功后即可查看时间线。',
  historyTableTime: '探测时间',
  historyTableStatus: '状态',
  historyTableLatency: '延迟',
  historyTableSummary: '摘要',
  latencyTrend: '延迟趋势',
  timelineAria: '24 小时探测状态时间线',
  timelineOld: '旧',
  timelineNew: '新',
  recentProbes: '最近探测',
  deleteTitle: (name: string) => `删除监控服务「${name}」`,
  deleteDescription: '删除后该服务不再参与巡检，其探测快照将一并级联删除。',
  deleteConsequence1: '从服务卡片、KPI 与全部巡检范围中移除。',
  deleteConsequence2: '级联删除该服务的全部历史探测快照（ON DELETE CASCADE）。',
  deleteConsequence3: '不会影响被监控的上游服务本身。',
  deleteConfirm: '删除服务',
  matrixEyebrow: 'EXTENSION MATRIX · 插件扩展能力矩阵',
  matrixTitle: '插件扩展能力矩阵',
  matrixDesc:
    '控制台完全由插件元数据驱动：配置表单、指标、筛选与历史视图全部自动生成，新增监控类型无需改动前端。',
  matrixEmpty: '尚无已注册插件',
  matrixEmptyHint: '在 backend/app/plugins/ 下新增 ServicePlugin 子类并注册即可。',
  colPlugin: 'plugin_type',
  colName: '显示名称',
  colCategory: '分类',
  colCapabilities: '能力',
  colFields: '配置字段',
  fieldCount: (n: number) => `${formatInteger(n)} 个字段`,
  requiredCount: (n: number) => `${formatInteger(n)} 必填`,
  devNoteTitle: '扩展一种新监控类型 = 新增一个插件文件',
  devNoteBefore: '在 ',
  devNotePath: 'backend/app/plugins/',
  devNoteMiddle: ' 下新增一个 ',
  devNoteClass: 'ServicePlugin',
  devNoteAfterClass: ' 子类：声明 ',
  devNoteSchema: 'PluginMetadata.config_schema',
  devNoteProbe: ' 并实现 ',
  devNoteProbeMethod: 'async probe()',
  devNoteRegister: '，再在 ',
  devNoteRegistry: 'registry.py',
  devNoteAfterRegistry:
    ' 注册一行即可。服务卡片、动态表单、筛选与历史视图会自动出现——无需修改本页。Redis、Kafka、ClickHouse、PostgreSQL 等监控均可复用同一模式。',
  roadmap: ['Redis', 'Kafka', 'ClickHouse', 'PostgreSQL', 'Sentinel'] as const,
} as const;

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

const SECRET_MASK = '***';
const STATUS_ORDER: ServiceProbeStatus[] = [
  'healthy',
  'warning',
  'unhealthy',
  'unreachable',
];

interface MetricPill {
  key: string;
  label: string;
  value: string;
  tone: ServiceStatusTone | 'neutral';
  title?: string;
}

const METRIC_LABELS: Record<string, string> = {
  http_status: 'HTTP',
  body_bytes: '响应体',
  checks_total: '检查项',
  workers_active: 'Worker',
  disk_usage_percent: '磁盘',
  cpu_usage_percent: 'CPU',
  service_version: '版本',
  server_version: '版本',
  environment: '环境',
  threads_connected: '连接数',
  uptime_s: 'Uptime',
  slow_queries: '慢查询',
  questions: 'Queries',
  read_only: '读写',
};

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zhError(error.code);
    if (error.message && error.message !== error.code) return error.message;
    return known ?? error.message;
  }
  return error instanceof Error ? error.message : '未知错误';
}

function zhError(code: string): string | null {
  // The global dictionary is intentionally not widened here; messages from
  // the BFF are already localized, this is only a last-resort fallback.
  if (code === 'NETWORK_ERROR') return '网络错误，请检查控制台连接。';
  if (code === 'VALIDATION_ERROR') return '字段校验失败，请检查表单。';
  if (code === 'FORBIDDEN') return '没有执行该操作的权限。';
  if (code === 'NOT_FOUND') return '目标服务不存在。';
  return null;
}

function availabilityColor(pct: number | null): string {
  if (pct === null) return 'var(--text-faint)';
  if (pct >= 99.5) return 'var(--ok-ink)';
  if (pct >= 95) return 'var(--warn-ink)';
  return 'var(--danger-ink)';
}

function availabilityTone(pct: number | null): ServiceStatusTone {
  if (pct === null) return 'muted';
  if (pct >= 99.5) return 'ok';
  if (pct >= 95) return 'warn';
  return 'danger';
}

function metricToneClass(tone: MetricPill['tone']): string {
  if (tone === 'ok') return 'text-ok-ink';
  if (tone === 'warn') return 'text-warn-ink';
  if (tone === 'danger') return 'text-danger-ink';
  if (tone === 'muted') return 'text-faint';
  return 'text-ink';
}

function humanizeMetricKey(key: string): string {
  return key.replace(/_/g, ' ');
}

function numberMetric(metrics: Record<string, unknown>, key: string): number | null {
  const value = metrics[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function stringMetric(metrics: Record<string, unknown>, key: string): string | null {
  const value = metrics[key];
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

function formatPreviewValue(value: unknown): string {
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  if (typeof value === 'string') {
    return value.length > 42 ? `${value.slice(0, 42)}…` : value;
  }
  return '—';
}

function metricPills(service: ServiceItem): { pills: MetricPill[]; hidden: number } {
  const metrics = service.last_metrics ?? {};
  const consumed = new Set<string>();
  const pills: MetricPill[] = [];

  const push = (
    key: string,
    label: string,
    value: string,
    tone: MetricPill['tone'] = 'neutral',
  ) => {
    consumed.add(key);
    pills.push({ key, label, value, tone });
  };

  const checksTotal = numberMetric(metrics, 'checks_total');
  if (checksTotal !== null) {
    const healthy = numberMetric(metrics, 'checks_healthy') ?? 0;
    push(
      'checks_total',
      '检查项',
      `${formatInteger(healthy)}/${formatInteger(checksTotal)}`,
      healthy >= checksTotal ? 'ok' : 'warn',
    );
    consumed.add('checks_healthy');
  }

  const httpStatus = numberMetric(metrics, 'http_status');
  if (httpStatus !== null) {
    push(
      'http_status',
      'HTTP',
      formatInteger(httpStatus),
      httpStatus >= 500 ? 'danger' : httpStatus >= 400 ? 'warn' : 'neutral',
    );
  }

  const serverVersion =
    stringMetric(metrics, 'server_version') ?? stringMetric(metrics, 'service_version');
  if (serverVersion) {
    push('server_version', '版本', serverVersion);
    consumed.add('service_version');
  }

  const threads = numberMetric(metrics, 'threads_connected');
  if (threads !== null) {
    push('threads_connected', '连接数', formatInteger(threads));
  }

  const uptime = numberMetric(metrics, 'uptime_s');
  if (uptime !== null) {
    push('uptime_s', 'Uptime', formatDurationSec(uptime));
  }

  const slowQueries = numberMetric(metrics, 'slow_queries');
  if (slowQueries !== null) {
    push(
      'slow_queries',
      '慢查询',
      formatInteger(slowQueries),
      slowQueries > 0 ? 'warn' : 'neutral',
    );
  }

  const questions = numberMetric(metrics, 'questions');
  if (questions !== null) {
    push('questions', 'Queries', formatCompactNumber(questions));
  }

  const readOnly = metrics.read_only;
  if (readOnly === 0 || readOnly === 1 || typeof readOnly === 'boolean') {
    const isReadOnly = readOnly === 1 || readOnly === true;
    push(
      'read_only',
      '读写',
      isReadOnly ? '只读' : '可写',
      isReadOnly ? 'ok' : 'warn',
    );
  }

  const workers = numberMetric(metrics, 'workers_active');
  if (workers !== null) {
    push('workers_active', 'Worker', formatInteger(workers));
  }

  const disk = numberMetric(metrics, 'disk_usage_percent');
  if (disk !== null) {
    push(
      'disk_usage_percent',
      '磁盘',
      formatPercent(disk, 1),
      disk >= 90 ? 'danger' : disk >= 75 ? 'warn' : 'neutral',
    );
  }

  const cpu = numberMetric(metrics, 'cpu_usage_percent');
  if (cpu !== null) {
    push(
      'cpu_usage_percent',
      'CPU',
      formatPercent(cpu, 1),
      cpu >= 90 ? 'danger' : cpu >= 75 ? 'warn' : 'neutral',
    );
  }

  const environment = stringMetric(metrics, 'environment');
  if (environment) {
    push('environment', '环境', environment);
  }

  const bodyBytes = numberMetric(metrics, 'body_bytes');
  if (bodyBytes !== null) {
    push('body_bytes', '响应体', formatBytes(bodyBytes));
  }

  for (const [key, value] of Object.entries(metrics)) {
    if (consumed.has(key)) continue;
    if (typeof value === 'number' && Number.isFinite(value)) {
      push(key, humanizeMetricKey(key), formatCompactNumber(value));
    } else if (typeof value === 'string' && value.trim()) {
      push(key, humanizeMetricKey(key), value.trim());
    } else if (typeof value === 'boolean') {
      push(key, humanizeMetricKey(key), value ? '是' : '否');
    }
  }

  const maxVisible = 8;
  return {
    pills: pills.slice(0, maxVisible),
    hidden: Math.max(0, pills.length - maxVisible),
  };
}

function PluginIcon({ icon, size = 14 }: { icon?: string | null; size?: number }) {
  const common = { size, strokeWidth: 1.8, 'aria-hidden': true };
  if (icon === 'sqlfluff') return <DatabaseZap {...common} />;
  if (icon === 'mysql') return <Database {...common} />;
  if (icon === 'http') return <Globe {...common} />;
  return <Boxes {...common} />;
}

/* ------------------------------------------------------------------ */
/* Small presentational pieces                                         */
/* ------------------------------------------------------------------ */

function KpiCell({
  label,
  value,
  hint,
  color,
  icon,
}: {
  label: string;
  value: string;
  hint: ReactNode;
  color?: string;
  icon: ReactNode;
}) {
  return (
    <div className="min-w-0 bg-panel px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <span className="eyebrow truncate">{label}</span>
        <span className="shrink-0 text-faint" aria-hidden="true">
          {icon}
        </span>
      </div>
      <div
        className="tnum mt-1.5 text-[24px] font-medium leading-none tracking-[-0.02em]"
        style={color ? { color } : undefined}
      >
        {value}
      </div>
      <div className="mt-1.5 truncate text-[9.5px] text-faint">{hint}</div>
    </div>
  );
}

function MetricCell({
  label,
  value,
  hint,
  valueClassName,
  valueStyle,
  title,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  valueClassName?: string;
  valueStyle?: React.CSSProperties;
  title?: string;
}) {
  return (
    <div className="min-w-0 bg-panel px-3 py-2.5">
      <div className="eyebrow truncate">{label}</div>
      <div
        className={cn(
          'tnum mt-1 truncate text-[16px] font-medium leading-tight tracking-[-0.01em] text-ink',
          valueClassName,
        )}
        style={valueStyle}
        title={title}
      >
        {value}
      </div>
      {hint && (
        <div className="mt-0.5 truncate text-[9px] text-faint" title={typeof hint === 'string' ? hint : undefined}>
          {hint}
        </div>
      )}
    </div>
  );
}

function ProbeResultCard({ probe }: { probe: ServiceProbe }) {
  const accent = serviceStatusColor(probe.status);
  const metrics = Object.entries(probe.metrics ?? {})
    .filter(
      ([, value]) =>
        typeof value === 'string' ||
        typeof value === 'number' ||
        typeof value === 'boolean',
    )
    .slice(0, 4);

  return (
    <div
      className={cn(
        'overflow-hidden rounded-[4px] border',
        probe.status === 'healthy'
          ? 'border-[color-mix(in_srgb,var(--ok)_30%,transparent)]'
          : probe.status === 'warning'
            ? 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)]'
            : 'border-[color-mix(in_srgb,var(--danger)_30%,transparent)]',
      )}
    >
      <div
        className="flex flex-wrap items-center gap-2 px-3 py-2"
        style={{ backgroundColor: `color-mix(in srgb, ${accent} 7%, transparent)` }}
      >
        <Badge tone={serviceStatusTone(probe.status)} size="sm" dot>
          {serviceStatusLabel(probe.status)}
        </Badge>
        <span className="tnum text-[11px] text-ink">
          延迟 {formatDurationMs(probe.latency_ms)}
        </span>
        <span className="ml-auto mono text-[9px] tracking-[0.08em] text-faint">
          LIVE PROBE
        </span>
      </div>
      <div className="border-t border-line px-3 py-2">
        <div className="text-[11px] leading-relaxed text-ink">
          {probe.summary || '探测完成'}
        </div>
        {metrics.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {metrics.map(([key, value]) => (
              <span
                key={key}
                className="inline-flex items-center gap-1.5 rounded-[3px] border border-line bg-panel2 px-1.5 py-[2px]"
              >
                <span className="text-[9px] text-faint">
                  {METRIC_LABELS[key] ?? humanizeMetricKey(key)}
                </span>
                <span className="mono max-w-[160px] truncate text-[10px] text-ink">
                  {formatPreviewValue(value)}
                </span>
              </span>
            ))}
          </div>
        )}
        {probe.error && (
          <div
            className={cn(
              'mono mt-1.5 break-words rounded-[3px] border px-2 py-1 text-[10px] leading-relaxed',
              probe.status === 'warning'
                ? 'border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-warn-soft text-warn-ink'
                : 'border-[color-mix(in_srgb,var(--danger)_28%,transparent)] bg-danger-soft text-danger-ink',
            )}
          >
            {probe.error}
          </div>
        )}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Service history panel                                               */
/* ------------------------------------------------------------------ */

function ServiceHistoryPanel({ serviceId }: { serviceId: number }) {
  const history = useServiceHistory(serviceId, 24);
  const items = history.data?.items ?? [];
  const timeline = useMemo(() => [...items].reverse().slice(-240), [items]);
  const sparkline = history.data?.latency_sparkline ?? history.data?.sparkline ?? [];
  const finite = sparkline.filter(
    (value): value is number => typeof value === 'number' && Number.isFinite(value),
  );
  const minLatency = finite.length > 0 ? Math.min(...finite) : null;
  const maxLatency = finite.length > 0 ? Math.max(...finite) : null;
  const availability = history.data?.availability_pct ?? null;

  return (
    <div className="border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_26%,transparent)] px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="eyebrow">{copy.historyEyebrow}</div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={availabilityTone(availability)} size="sm">
            可用率 {formatPercent(availability, 2)}
          </Badge>
          <Badge tone="neutral" size="sm" mono>
            {formatInteger(history.data?.probe_count ?? items.length)} SNAPSHOTS
          </Badge>
          {history.data && (
            <span className="mono text-[9px] text-faint">
              since {formatDateTime(history.data.since, { includeZone: true })}
            </span>
          )}
        </div>
      </div>

      {history.isPending ? (
        <div className="mt-3">
          <SkeletonRows rows={3} />
        </div>
      ) : history.isError ? (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-3 text-[10.5px] text-danger-ink">
          <span>
            {copy.historyFailed} · {errorText(history.error)}
          </span>
          <Button variant="secondary" size="sm" onClick={() => void history.refetch()}>
            {copy.retry}
          </Button>
        </div>
      ) : items.length === 0 ? (
        <EmptyState compact title={copy.historyEmpty} description={copy.historyEmptyHint} />
      ) : (
        <>
          <div
            className="mt-2.5 flex h-7 items-stretch gap-px overflow-hidden rounded-[2px]"
            role="img"
            aria-label={copy.timelineAria}
          >
            {timeline.map((snapshot, index) => (
              <span
                key={`${snapshot.id ?? 'snapshot'}-${snapshot.probed_at ?? index}`}
                className="min-w-[2px] flex-1"
                style={{ backgroundColor: serviceStatusColor(snapshot.status) }}
                title={[
                  formatDateTime(snapshot.probed_at, { includeZone: true }),
                  serviceStatusLabel(snapshot.status),
                  formatDurationMs(snapshot.latency_ms),
                  snapshot.error ?? snapshot.summary ?? '',
                ]
                  .filter(Boolean)
                  .join(' · ')}
              />
            ))}
          </div>

          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[9px] text-faint">
            {STATUS_ORDER.map((status) => (
              <span key={status} className="inline-flex items-center gap-1">
                <span
                  aria-hidden="true"
                  className="size-[5px] rounded-full"
                  style={{ backgroundColor: serviceStatusColor(status) }}
                />
                {SERVICE_STATUS_LABELS[status]}
              </span>
            ))}
            <span className="ml-auto mono">
              {copy.timelineOld} → {copy.timelineNew}
            </span>
          </div>

          <div className="mt-3 grid gap-3 xl:grid-cols-[minmax(0,1fr)_260px]">
            <div className="min-w-0">
              <div className="eyebrow mb-1.5">{copy.recentProbes}</div>
              <div className="max-h-[188px] overflow-auto rounded-[4px] border border-line">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>{copy.historyTableTime}</th>
                      <th>{copy.historyTableStatus}</th>
                      <th className="text-right">{copy.historyTableLatency}</th>
                      <th>{copy.historyTableSummary}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.slice(0, 8).map((snapshot, index) => (
                      <tr key={`${snapshot.id ?? 'row'}-${snapshot.probed_at ?? index}`}>
                        <td>
                          <span className="mono whitespace-nowrap text-[10px] text-muted">
                            {formatDateTime(snapshot.probed_at, { includeZone: true })}
                          </span>
                        </td>
                        <td>
                          <Badge
                            tone={serviceStatusTone(snapshot.status)}
                            size="sm"
                            dot
                          >
                            {serviceStatusLabel(snapshot.status)}
                          </Badge>
                        </td>
                        <td className="tnum whitespace-nowrap text-right">
                          {formatDurationMs(snapshot.latency_ms)}
                        </td>
                        <td>
                          <span
                            className={cn(
                              'block max-w-[260px] truncate text-[10px]',
                              snapshot.error ? 'text-danger-ink' : 'text-faint',
                            )}
                            title={snapshot.error ?? snapshot.summary ?? undefined}
                          >
                            {snapshot.error ?? snapshot.summary ?? '—'}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="panel-inset min-w-0 p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="eyebrow">{copy.latencyTrend}</span>
                <span className="mono text-[9px] text-faint">
                  {formatInteger(finite.length)} pts
                </span>
              </div>
              <div className="mt-2">
                <Sparkline data={sparkline} height={54} color="var(--accent)" />
              </div>
              <div className="mt-1.5 flex items-center justify-between text-[9px] text-faint">
                <span className="mono">{formatDurationMs(minLatency)}</span>
                <span>min → max</span>
                <span className="mono">{formatDurationMs(maxLatency)}</span>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Service card                                                        */
/* ------------------------------------------------------------------ */

interface ServiceCardProps {
  service: ServiceItem;
  expanded: boolean;
  probing: boolean;
  toggling: boolean;
  canProbe: boolean;
  canMutate: boolean;
  probeBlockedReason?: string;
  writeBlockedReason?: string;
  onProbe: () => void;
  onToggle: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onToggleHistory: () => void;
}

function ServiceCard({
  service,
  expanded,
  probing,
  toggling,
  canProbe,
  canMutate,
  probeBlockedReason,
  writeBlockedReason,
  onProbe,
  onToggle,
  onEdit,
  onDelete,
  onToggleHistory,
}: ServiceCardProps) {
  const status = service.last_status;
  const statusLabelText = status ? serviceStatusLabel(status) : copy.pendingProbe;
  const tone = status ? serviceStatusTone(status) : 'muted';
  const hairline = service.enabled ? serviceStatusColor(status) : 'var(--text-faint)';
  const availability = service.availability_pct;
  const metricInfo = metricPills(service);
  const pluginLabel = service.plugin_display_name ?? service.plugin_type;
  const summaryText = service.last_summary || service.description || copy.summaryPending;

  return (
    <Card className="relative overflow-hidden">
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-[2px]"
        style={{ backgroundColor: hairline }}
      />

      <div className="flex flex-wrap items-start justify-between gap-3 px-4 pb-3 pt-4">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          <span
            aria-hidden="true"
            className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-[5px] border border-line bg-panel2 text-accent-ink"
          >
            <PluginIcon icon={service.icon} size={15} />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <h2 className="min-w-0 truncate text-[14px] font-semibold tracking-[-0.005em] text-ink">
                {service.name}
              </h2>
              <Badge tone={service.enabled ? 'ok' : 'muted'} size="sm" dot>
                {service.enabled ? copy.enabled : copy.disabled}
              </Badge>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              <Badge
                tone="neutral"
                size="sm"
                icon={<FolderTree size={9} strokeWidth={1.9} />}
              >
                {service.group_name}
              </Badge>
              <Badge
                tone="accent"
                size="sm"
                icon={<PluginIcon icon={service.icon} size={9} />}
              >
                {pluginLabel}
              </Badge>
              <Badge tone={tone} size="sm" dot>
                {statusLabelText}
              </Badge>
              {service.category && (
                <span className="text-[9px] text-faint">{service.category}</span>
              )}
            </div>
            <div className="mono mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[9px] text-faint">
              <span>#{service.id}</span>
              <span aria-hidden="true">·</span>
              <span>{service.plugin_type}</span>
              <span aria-hidden="true">·</span>
              <span>{copy.pollHint(service.poll_interval_s)}</span>
            </div>
          </div>
        </div>

        <div className="hidden shrink-0 items-center gap-1.5 sm:flex">
          {service.capabilities.slice(0, 3).map((capability) => (
            <span
              key={capability}
              className="mono rounded-[2px] border border-line bg-panel2 px-1 py-[1px] text-[8.5px] text-faint"
            >
              {capability}
            </span>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-3 gap-px border-t border-line bg-line">
        <MetricCell
          label={copy.availability}
          value={formatPercent(availability, 2)}
          hint={copy.availabilityHint(service.probe_count)}
          valueStyle={{ color: availabilityColor(availability) }}
        />
        <MetricCell
          label={copy.latency}
          value={formatDurationMs(service.last_latency_ms)}
          hint={copy.latencyHint}
        />
        <MetricCell
          label={copy.lastProbe}
          value={
            service.last_probed_at ? formatClock(service.last_probed_at) : copy.neverProbed
          }
          hint={service.last_probed_at ? formatDate(service.last_probed_at) : undefined}
          valueClassName="text-[13px]"
          title={
            service.last_probed_at
              ? formatDateTime(service.last_probed_at, { includeZone: true })
              : undefined
          }
        />
      </div>

      <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-4 py-2">
        <span className="eyebrow mr-0.5">METRICS</span>
        {metricInfo.pills.length === 0 ? (
          <span className="text-[10px] text-faint">{copy.metricsEmpty}</span>
        ) : (
          metricInfo.pills.map((pill) => (
            <span
              key={pill.key}
              className="inline-flex h-[21px] max-w-full items-center gap-1.5 rounded-[3px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_45%,transparent)] px-1.5"
              title={pill.title ?? `${pill.label}: ${pill.value}`}
            >
              <span className="shrink-0 text-[9px] tracking-[0.04em] text-faint">
                {pill.label}
              </span>
              <span
                className={cn(
                  'mono max-w-[150px] truncate text-[10px]',
                  metricToneClass(pill.tone),
                )}
              >
                {pill.value}
              </span>
            </span>
          ))
        )}
        {metricInfo.hidden > 0 && (
          <span className="mono rounded-[3px] border border-dashed border-line-strong px-1.5 py-[2px] text-[9px] text-faint">
            +{metricInfo.hidden}
          </span>
        )}
      </div>

      <div className="flex items-start gap-2 border-t border-line px-4 py-2">
        <Activity
          size={10}
          strokeWidth={1.9}
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-faint"
        />
        <span
          className="min-w-0 flex-1 truncate text-[10.5px] leading-relaxed text-muted"
          title={summaryText}
        >
          {summaryText}
        </span>
      </div>

      {service.last_error && (
        <div
          className={cn(
            'flex items-start gap-2 border-t px-4 py-1.5 text-[10px] leading-relaxed',
            service.last_status === 'warning'
              ? 'border-[color-mix(in_srgb,var(--warn)_24%,transparent)] bg-warn-soft text-warn-ink'
              : 'border-[color-mix(in_srgb,var(--danger)_24%,transparent)] bg-danger-soft text-danger-ink',
          )}
        >
          <ShieldAlert size={10} strokeWidth={1.9} className="mt-0.5 shrink-0" />
          <span className="mono min-w-0 break-words">{service.last_error}</span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2">
        <div className="flex min-w-0 items-center gap-3 text-[9.5px] text-faint">
          <span className="inline-flex items-center gap-1">
            <Clock3 size={9} strokeWidth={1.9} aria-hidden="true" />
            {copy.pollHint(service.poll_interval_s)}
          </span>
          <span className="hidden truncate text-[9px] text-faint sm:inline">
            {formatInteger(service.probe_count)} probes / 24h
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1">
          {service.plugin_type === 'sqlfluff' && (
            <Link
              to="/"
              className="link-quiet inline-flex h-6 items-center gap-1 rounded-[3px] px-1.5 text-[10.5px] font-medium"
              title={copy.openOverviewTitle}
            >
              {copy.openOverview}
              <ArrowRight size={10} strokeWidth={2} aria-hidden="true" />
            </Link>
          )}
          <Button
            variant="secondary"
            size="sm"
            loading={probing}
            disabled={!canProbe || probing || toggling}
            title={probeBlockedReason}
            leadingIcon={
              probing ? undefined : <RefreshCw size={11} strokeWidth={1.9} />
            }
            onClick={onProbe}
          >
            {probing ? copy.probing : copy.probe}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            disabled={toggling}
            onClick={onToggleHistory}
            trailingIcon={
              <ChevronDown
                size={11}
                strokeWidth={1.9}
                className={cn(
                  'transition-transform duration-[140ms]',
                  expanded && 'rotate-180',
                )}
              />
            }
          >
            {expanded ? copy.hideHistory : copy.history}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={copy.edit}
            title={canMutate ? copy.edit : writeBlockedReason}
            disabled={!canMutate || toggling}
            onClick={onEdit}
          >
            <Pencil size={12} strokeWidth={1.9} />
          </Button>
          <Button
            variant="ghost"
            size="sm"
            loading={toggling}
            disabled={!canMutate || toggling}
            title={canMutate ? (service.enabled ? copy.disable : copy.enable) : writeBlockedReason}
            leadingIcon={
              toggling ? undefined : <Power size={11} strokeWidth={1.9} />
            }
            onClick={onToggle}
          >
            {service.enabled ? copy.disable : copy.enable}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={copy.delete}
            title={canMutate ? copy.delete : writeBlockedReason}
            disabled={!canMutate || toggling}
            onClick={onDelete}
          >
            <Trash2 size={12} strokeWidth={1.9} />
          </Button>
        </div>
      </div>

      {expanded && <ServiceHistoryPanel serviceId={service.id} />}
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Schema-driven add / edit dialog                                     */
/* ------------------------------------------------------------------ */

type ConfigValueMap = Record<string, string | boolean>;
type FormErrors = Record<string, string>;

function initialConfigValues(
  plugin: ServicePluginMetadata,
  service: ServiceItem | null,
): ConfigValueMap {
  const values: ConfigValueMap = {};
  const samePlugin = service !== null && service.plugin_type === plugin.plugin_type;
  for (const spec of plugin.config_schema) {
    if (spec.field_type === 'password') {
      values[spec.key] = '';
      continue;
    }
    const stored = samePlugin ? service?.config[spec.key] : undefined;
    if (spec.field_type === 'boolean') {
      values[spec.key] =
        typeof stored === 'boolean' ? stored : Boolean(spec.default);
      continue;
    }
    if (stored !== undefined && stored !== null) {
      values[spec.key] = String(stored);
    } else if (spec.default !== null && spec.default !== undefined) {
      values[spec.key] = String(spec.default);
    } else {
      values[spec.key] = '';
    }
  }
  return values;
}

interface ConfigBuildOptions {
  /** Password keys whose stored secret should be kept when the field is blank. */
  keepStoredPasswordKeys: ReadonlySet<string>;
  forTest: boolean;
}

type ConfigBuildResult =
  | { ok: true; config: Record<string, unknown> }
  | { ok: false; errors: FormErrors; message?: string };

function buildConfigPayload(
  plugin: ServicePluginMetadata,
  values: ConfigValueMap,
  options: ConfigBuildOptions,
): ConfigBuildResult {
  const errors: FormErrors = {};
  const config: Record<string, unknown> = {};
  let passwordBlocked = false;

  for (const spec of plugin.config_schema) {
    const raw = values[spec.key];
    if (spec.field_type === 'boolean') {
      config[spec.key] = Boolean(raw);
      continue;
    }

    const text = typeof raw === 'string' ? raw : raw == null ? '' : String(raw);

    if (spec.field_type === 'password') {
      if (text === '') {
        if (options.keepStoredPasswordKeys.has(spec.key)) {
          if (options.forTest) passwordBlocked = true;
          continue;
        }
        if (spec.required) errors[spec.key] = copy.requiredField(spec.label);
        continue;
      }
      config[spec.key] = text;
      continue;
    }

    const trimmed = text.trim();
    if (!trimmed) {
      if (spec.required) {
        errors[spec.key] = copy.requiredField(spec.label);
        continue;
      }
      // Sending '' lets the plugin normalize optional blanks back to defaults.
      config[spec.key] = '';
      continue;
    }

    if (spec.field_type === 'number') {
      const parsed = Number(trimmed);
      if (!Number.isFinite(parsed)) {
        errors[spec.key] = copy.numberField(spec.label);
        continue;
      }
      // Python distinguishes `3306` (int) from `5.0` (float), but JSON does
      // not. Only the two schemas' integer fields reject decimals:
      // mysql_probe.port and http_generic.expected_status.
      const integerOnly = spec.key === 'port' || spec.key === 'expected_status';
      if (integerOnly && !Number.isInteger(parsed)) {
        errors[spec.key] = copy.integerField(spec.label);
        continue;
      }
      config[spec.key] = parsed;
      continue;
    }

    if (spec.field_type === 'select') {
      const allowed = new Set(spec.options.map((option) => option.value));
      if (allowed.size > 0 && !allowed.has(trimmed)) {
        errors[spec.key] = copy.selectField(spec.label);
        continue;
      }
      config[spec.key] = trimmed;
      continue;
    }

    config[spec.key] = trimmed;
  }

  if (Object.keys(errors).length > 0) return { ok: false, errors };
  if (passwordBlocked) {
    return { ok: false, errors: {}, message: copy.testPasswordRequired };
  }
  return { ok: true, config };
}

function validateCommonForm(input: {
  name: string;
  groupName: string;
  description: string;
  pollInterval: string;
}): FormErrors {
  const errors: FormErrors = {};
  const name = input.name.trim();
  if (!name) errors.name = copy.nameRequired;
  else if (name.length > 255) errors.name = copy.nameTooLong;

  const group = input.groupName.trim();
  if (!group) errors.group_name = copy.groupRequired;
  else if (group.length > 100) errors.group_name = copy.groupTooLong;

  if (input.description.trim().length > 1000) errors.description = copy.descTooLong;

  const interval = Number(input.pollInterval);
  if (
    !input.pollInterval.trim() ||
    !Number.isInteger(interval) ||
    interval < 10 ||
    interval > 86400
  ) {
    errors.poll_interval_s = copy.intervalInvalid;
  }
  return errors;
}

function firstFormError(errors: FormErrors): string | null {
  return Object.values(errors)[0] ?? null;
}

interface ServiceEditorDialogProps {
  mode: 'create' | 'edit';
  service: ServiceItem | null;
  plugins: ServicePluginMetadata[];
  pluginsLoading: boolean;
  pluginsError: string | null;
  groups: string[];
  canTest: boolean;
  canMutate: boolean;
  blockedReason?: string;
  onClose: () => void;
}

function ServiceEditorDialog({
  mode,
  service,
  plugins,
  pluginsLoading,
  pluginsError,
  groups,
  canTest,
  canMutate,
  blockedReason,
  onClose,
}: ServiceEditorDialogProps) {
  const { toast } = useToast();
  const createMutation = useCreateService();
  const updateMutation = useUpdateService();
  const testMutation = useTestService();
  const titleId = useId();

  const [pluginType, setPluginType] = useState(
    () => service?.plugin_type ?? plugins[0]?.plugin_type ?? '',
  );
  const [configValues, setConfigValues] = useState<ConfigValueMap>(() => {
    const plugin = plugins.find(
      (candidate) =>
        candidate.plugin_type === (service?.plugin_type ?? plugins[0]?.plugin_type),
    );
    return plugin ? initialConfigValues(plugin, service) : {};
  });
  const [showPasswords, setShowPasswords] = useState<Record<string, boolean>>({});

  const [name, setName] = useState(service?.name ?? '');
  const [groupName, setGroupName] = useState(service?.group_name ?? '默认分组');
  const [description, setDescription] = useState(service?.description ?? '');
  const [pollInterval, setPollInterval] = useState(
    String(service?.poll_interval_s ?? 60),
  );
  const [enabled, setEnabled] = useState(service?.enabled ?? true);

  const [fieldErrors, setFieldErrors] = useState<FormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<ServiceTestResponse | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const selectedPlugin = useMemo(
    () => plugins.find((plugin) => plugin.plugin_type === pluginType) ?? null,
    [plugins, pluginType],
  );

  // If plugins load after the dialog opened, select the first one for a new
  // service (an edit keeps its own type even if its plugin was unregistered).
  useEffect(() => {
    if (plugins.length === 0) return;
    const current = plugins.find((plugin) => plugin.plugin_type === pluginType);
    if (current) {
      // Plugins can resolve after the dialog opened (e.g. edit clicked during
      // the initial metadata fetch); hydrate the schema defaults then.
      if (
        current.config_schema.length > 0 &&
        Object.keys(configValues).length === 0
      ) {
        setConfigValues(initialConfigValues(current, service));
      }
      return;
    }
    if (mode === 'edit' && service) return;
    const first = plugins[0];
    setPluginType(first.plugin_type);
    setConfigValues(initialConfigValues(first, null));
  }, [plugins, pluginType, mode, service, configValues]);

  const keepStoredPasswordKeys = useMemo(() => {
    const keys = new Set<string>();
    if (
      mode === 'edit' &&
      service &&
      selectedPlugin &&
      service.plugin_type === selectedPlugin.plugin_type
    ) {
      for (const spec of selectedPlugin.config_schema) {
        if (
          spec.field_type === 'password' &&
          service.config[spec.key] === SECRET_MASK
        ) {
          keys.add(spec.key);
        }
      }
    }
    return keys;
  }, [mode, service, selectedPlugin]);

  const groupOptions = useMemo(
    () =>
      Array.from(
        new Set([
          ...groups,
          '默认分组',
          '核心服务',
          '基础设施',
          '业务系统',
        ]),
      ),
    [groups],
  );

  const pluginChanged =
    mode === 'edit' &&
    service !== null &&
    selectedPlugin !== null &&
    service.plugin_type !== selectedPlugin.plugin_type;

  const savePending = createMutation.isPending || updateMutation.isPending;

  const clearFieldError = (key: string) => {
    setFieldErrors((previous) => {
      if (!(key in previous)) return previous;
      const next = { ...previous };
      delete next[key];
      return next;
    });
  };

  const choosePlugin = (plugin: ServicePluginMetadata) => {
    if (plugin.plugin_type === pluginType) return;
    setPluginType(plugin.plugin_type);
    setConfigValues(initialConfigValues(plugin, service));
    setShowPasswords({});
    setFieldErrors({});
    setServerError(null);
    setTestResult(null);
    setTestError(null);
  };

  const updateConfigValue = (key: string, value: string | boolean) => {
    setConfigValues((previous) => ({ ...previous, [key]: value }));
    clearFieldError(key);
    setTestResult(null);
    setTestError(null);
  };

  const applyServerError = (error: unknown) => {
    if (error instanceof OpsApiError) {
      const field =
        typeof error.details?.field === 'string' ? error.details.field : null;
      const isKnownField =
        field !== null &&
        (['name', 'description', 'group_name', 'poll_interval_s'].includes(field) ||
          selectedPlugin?.config_schema.some((spec) => spec.key === field));
      if (field && isKnownField) {
        setFieldErrors((previous) => ({ ...previous, [field]: error.message }));
        return;
      }
      setServerError(errorText(error));
      return;
    }
    setServerError(error instanceof Error ? error.message : copy.updateFailed);
  };

  const runTest = () => {
    if (!selectedPlugin) {
      setTestError(copy.testNoPlugin);
      return;
    }
    const built = buildConfigPayload(selectedPlugin, configValues, {
      keepStoredPasswordKeys,
      forTest: true,
    });
    if (!built.ok) {
      setFieldErrors((previous) => ({ ...previous, ...built.errors }));
      setTestResult(null);
      setTestError(built.message ?? firstFormError(built.errors) ?? copy.configInvalid);
      return;
    }
    setTestError(null);
    setTestResult(null);
    testMutation.mutate(
      { plugin_type: selectedPlugin.plugin_type, config: built.config },
      {
        onSuccess: (result) => setTestResult(result),
        onError: (error) => {
          setTestResult(null);
          setTestError(`${copy.testFailed} · ${errorText(error)}`);
        },
      },
    );
  };

  const save = () => {
    if (!selectedPlugin) {
      setServerError(copy.testNoPlugin);
      return;
    }
    const commonErrors = validateCommonForm({
      name,
      groupName,
      description,
      pollInterval,
    });
    const built = buildConfigPayload(selectedPlugin, configValues, {
      keepStoredPasswordKeys,
      forTest: false,
    });

    if (!built.ok || Object.keys(commonErrors).length > 0) {
      setFieldErrors({
        ...commonErrors,
        ...(built.ok ? {} : built.errors),
      });
      setServerError(built.ok ? null : built.message ?? null);
      return;
    }

    setFieldErrors({});
    setServerError(null);

    const onSuccess = (response: {
      item: ServiceItem;
      probe: ServiceProbe;
    }) => {
      toast({
        title: mode === 'edit' ? copy.updateDone : copy.createDone,
        description: `${response.item.name} · ${serviceStatusLabel(response.probe.status)} · ${formatDurationMs(response.probe.latency_ms)}`,
        variant:
          response.probe.status === 'healthy'
            ? 'success'
            : response.probe.status === 'warning'
              ? 'warning'
              : 'error',
      });
      onClose();
    };
    const onError = (error: unknown) => applyServerError(error);

    const commonBody = {
      name: name.trim(),
      description: description.trim(),
      group_name: groupName.trim(),
      enabled,
      poll_interval_s: Number(pollInterval),
      plugin_type: selectedPlugin.plugin_type,
    };

    if (mode === 'edit' && service) {
      updateMutation.mutate(
        { id: service.id, body: { ...commonBody, config: built.config } },
        { onSuccess, onError },
      );
    } else {
      createMutation.mutate(
        { ...commonBody, config: built.config },
        { onSuccess, onError },
      );
    }
  };

  const renderField = (spec: ServicePluginFieldSpec): ReactNode => {
    const value =
      configValues[spec.key] ??
      (spec.field_type === 'boolean' ? false : '');
    const error = fieldErrors[spec.key];

    if (spec.field_type === 'boolean') {
      return (
        <label className="flex h-full items-center justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
          <span className="min-w-0">
            <span className="block text-[11.5px] text-ink">
              {spec.label}
              {spec.required && <span className="ml-1 text-danger-ink">*</span>}
            </span>
            {spec.help_text && (
              <span className="mt-0.5 block text-[10px] leading-relaxed text-faint">
                {spec.help_text}
              </span>
            )}
            {error && (
              <span role="alert" className="mt-0.5 block text-[10px] text-danger-ink">
                {error}
              </span>
            )}
          </span>
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => updateConfigValue(spec.key, event.target.checked)}
            className="size-4 shrink-0 accent-[var(--accent)]"
          />
        </label>
      );
    }

    if (spec.field_type === 'password') {
      const keepStored = keepStoredPasswordKeys.has(spec.key);
      const visible = Boolean(showPasswords[spec.key]);
      return (
        <Input
          label={spec.label}
          type={visible ? 'text' : 'password'}
          value={typeof value === 'string' ? value : ''}
          onChange={(event) => updateConfigValue(spec.key, event.target.value)}
          placeholder={
            keepStored
              ? copy.passwordKeep
              : spec.placeholder ?? `${spec.label}`
          }
          hint={
            keepStored
              ? spec.help_text
                ? `${copy.passwordStoredHint} ${spec.help_text}`
                : copy.passwordStoredHint
              : spec.help_text ?? undefined
          }
          error={error}
          required={spec.required && !keepStored}
          autoComplete="new-password"
          spellCheck={false}
          mono
          trailing={
            <button
              type="button"
              onClick={() =>
                setShowPasswords((previous) => ({
                  ...previous,
                  [spec.key]: !previous[spec.key],
                }))
              }
              aria-label={visible ? '隐藏密码' : '显示密码'}
              title={visible ? '隐藏密码' : '显示密码'}
              className="mr-1 inline-flex size-6 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
            >
              {visible ? (
                <EyeOff size={13} strokeWidth={1.8} />
              ) : (
                <Eye size={13} strokeWidth={1.8} />
              )}
            </button>
          }
        />
      );
    }

    if (spec.field_type === 'select') {
      return (
        <Select
          label={
            <>
              {spec.label}
              {spec.required && <span className="ml-1 text-danger-ink">*</span>}
            </>
          }
          value={typeof value === 'string' ? value : ''}
          onChange={(event) => updateConfigValue(spec.key, event.target.value)}
          options={spec.options.map((option) => ({
            value: option.value,
            label: option.label,
          }))}
          hint={spec.help_text ?? undefined}
          error={error}
        />
      );
    }

    if (spec.field_type === 'number') {
      return (
        <Input
          label={spec.label}
          value={typeof value === 'string' ? value : ''}
          onChange={(event) => updateConfigValue(spec.key, event.target.value)}
          placeholder={spec.placeholder ?? undefined}
          hint={spec.help_text ?? undefined}
          error={error}
          required={spec.required}
          inputMode="decimal"
          autoComplete="off"
          spellCheck={false}
          mono
        />
      );
    }

    return (
      <Input
        label={spec.label}
        value={typeof value === 'string' ? value : ''}
        onChange={(event) => updateConfigValue(spec.key, event.target.value)}
        placeholder={spec.placeholder ?? undefined}
        hint={spec.help_text ?? undefined}
        error={error}
        required={spec.required}
        autoComplete="off"
        spellCheck={false}
        mono
      />
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open && !savePending) onClose();
      }}
      labelledBy={titleId}
      closeOnScrim={!savePending}
      closeOnEscape={!savePending}
      className="max-w-[780px]"
    >
      <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <div className="eyebrow">
            {mode === 'edit' ? copy.editEyebrow : copy.createEyebrow}
          </div>
          <h2 id={titleId} className="mt-1 text-[14px] font-semibold text-ink">
            {mode === 'edit' ? copy.editTitle : copy.createTitle}
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          disabled={savePending}
          aria-label={copy.close}
          title={copy.close}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-[3px] text-faint transition-colors hover:bg-panel2 hover:text-ink disabled:pointer-events-none disabled:opacity-40"
        >
          <X size={14} strokeWidth={1.8} />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        <section>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
            <div className="eyebrow">{copy.pluginSection}</div>
            {selectedPlugin && (
              <span className="mono text-[9px] text-faint">
                {selectedPlugin.plugin_type} · {selectedPlugin.category}
              </span>
            )}
          </div>
          <p className="mb-2 text-[10px] leading-relaxed text-faint">
            {copy.pluginSectionHint}
          </p>

          {pluginsLoading ? (
            <div className="rounded-[4px] border border-line p-3">
              <SkeletonRows rows={2} />
            </div>
          ) : pluginsError ? (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-3 py-2 text-[10.5px] leading-relaxed text-danger-ink"
            >
              {copy.pluginLoadFailed} · {pluginsError}
            </div>
          ) : plugins.length === 0 ? (
            <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft px-3 py-2">
              <div className="text-[11px] font-medium text-warn-ink">
                {copy.noPlugins}
              </div>
              <div className="mt-0.5 text-[10px] leading-relaxed text-muted">
                {copy.noPluginsHint}
              </div>
            </div>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2">
              {plugins.map((plugin) => {
                const selected = plugin.plugin_type === pluginType;
                return (
                  <button
                    key={plugin.plugin_type}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => choosePlugin(plugin)}
                    className={cn(
                      'flex flex-col items-start gap-1.5 rounded-[5px] border px-3 py-2.5 text-left transition-colors duration-[140ms]',
                      selected
                        ? 'border-[color-mix(in_srgb,var(--accent)_38%,transparent)] bg-accent-soft'
                        : 'border-line bg-panel2 hover:border-line-strong hover:bg-panel3',
                    )}
                  >
                    <span className="flex w-full items-start justify-between gap-2">
                      <span className="flex min-w-0 items-center gap-2">
                        <span
                          className={cn(
                            'flex size-7 shrink-0 items-center justify-center rounded-[4px] border',
                            selected
                              ? 'border-[color-mix(in_srgb,var(--accent)_32%,transparent)] bg-panel text-accent-ink'
                              : 'border-line bg-panel text-faint',
                          )}
                        >
                          <PluginIcon icon={plugin.icon} size={13} />
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate text-[12px] font-medium text-ink">
                            {plugin.display_name}
                          </span>
                          <span className="mono block truncate text-[9px] text-faint">
                            {plugin.plugin_type} · {plugin.category}
                          </span>
                        </span>
                      </span>
                      {selected ? (
                        <CheckCircle2
                          size={13}
                          strokeWidth={2}
                          aria-hidden="true"
                          className="mt-0.5 shrink-0 text-accent-ink"
                        />
                      ) : (
                        <CircleDot
                          size={13}
                          strokeWidth={1.8}
                          aria-hidden="true"
                          className="mt-0.5 shrink-0 text-faint"
                        />
                      )}
                    </span>
                    <span className="line-clamp-2 text-[10px] leading-relaxed text-muted">
                      {plugin.description}
                    </span>
                    <span className="flex flex-wrap gap-1">
                      {plugin.capabilities.slice(0, 5).map((capability) => (
                        <span
                          key={capability}
                          className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[8.5px] text-faint"
                        >
                          {capability}
                        </span>
                      ))}
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          {!selectedPlugin && pluginType && !pluginsLoading && plugins.length > 0 && (
            <div
              role="alert"
              className="mt-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft px-3 py-2 text-[10.5px] leading-relaxed text-warn-ink"
            >
              {copy.pluginMissing(pluginType)}
            </div>
          )}

          {pluginChanged && (
            <div className="mt-2 flex items-start gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_42%,transparent)] px-3 py-2 text-[10px] leading-relaxed text-faint">
              <AlertTriangle size={11} strokeWidth={1.8} className="mt-0.5 shrink-0" />
              <span>{copy.pluginChangedNote}</span>
            </div>
          )}
        </section>

        <section>
          <div className="eyebrow mb-1.5">{copy.commonSection}</div>
          <div className="grid gap-2.5 sm:grid-cols-2">
            <Input
              label={copy.formName}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                clearFieldError('name');
              }}
              placeholder={copy.formNamePlaceholder}
              error={fieldErrors.name}
              required
              maxLength={255}
              autoComplete="off"
            />
            <Input
              label={copy.formGroup}
              value={groupName}
              onChange={(event) => {
                setGroupName(event.target.value);
                clearFieldError('group_name');
              }}
              placeholder={copy.formGroupPlaceholder}
              hint={copy.formGroupHint}
              error={fieldErrors.group_name}
              required
              maxLength={100}
              list="service-group-suggestions"
              autoComplete="off"
            />
            <datalist id="service-group-suggestions">
              {groupOptions.map((group) => (
                <option key={group} value={group} />
              ))}
            </datalist>
            <div className="sm:col-span-2">
              <Input
                label={copy.formDescription}
                value={description}
                onChange={(event) => {
                  setDescription(event.target.value);
                  clearFieldError('description');
                }}
                placeholder={copy.formDescriptionPlaceholder}
                error={fieldErrors.description}
                maxLength={1000}
                autoComplete="off"
              />
            </div>
            <Input
              label={copy.formInterval}
              value={pollInterval}
              onChange={(event) => {
                setPollInterval(event.target.value);
                clearFieldError('poll_interval_s');
              }}
              hint={copy.formIntervalHint}
              error={fieldErrors.poll_interval_s}
              inputMode="numeric"
              autoComplete="off"
              mono
            />
            <label className="flex items-center justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
              <span className="min-w-0">
                <span className="block text-[11.5px] text-ink">{copy.formEnabled}</span>
                <span className="mt-0.5 block text-[10px] leading-relaxed text-faint">
                  {copy.formEnabledHint}
                </span>
              </span>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(event) => setEnabled(event.target.checked)}
                className="size-4 shrink-0 accent-[var(--accent)]"
              />
            </label>
          </div>
        </section>

        <section>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
            <div className="eyebrow">{copy.configSection}</div>
            {selectedPlugin && (
              <span className="mono text-[9px] text-faint">
                {formatInteger(selectedPlugin.config_schema.length)} fields ·{' '}
                {formatInteger(
                  selectedPlugin.config_schema.filter((spec) => spec.required).length,
                )}{' '}
                required
              </span>
            )}
          </div>
          {selectedPlugin ? (
            <div className="grid gap-2.5 sm:grid-cols-2">
              {selectedPlugin.config_schema.map((spec) => {
                const wide =
                  spec.field_type === 'text' &&
                  /(url|host|path|database|dsn|username)/i.test(spec.key);
                return (
                  <div key={spec.key} className={cn(wide && 'sm:col-span-2')}>
                    {renderField(spec)}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="rounded-[4px] border border-dashed border-line-strong px-3 py-3 text-[10.5px] text-faint">
              {copy.testNoPlugin}
            </div>
          )}
          <p className="mt-1.5 text-[10px] leading-relaxed text-faint">
            {copy.configSectionHint}
          </p>
        </section>

        <section className="rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_32%,transparent)] px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="secondary"
              loading={testMutation.isPending}
              disabled={!canTest || !selectedPlugin || savePending}
              title={!canTest ? copy.adminOnly : undefined}
              leadingIcon={
                testMutation.isPending ? undefined : <PlugZap size={11} strokeWidth={1.9} />
              }
              onClick={runTest}
            >
              {testMutation.isPending ? copy.testing : copy.test}
            </Button>
            <span className="min-w-0 flex-1 text-[10px] leading-relaxed text-faint">
              {copy.testHint}
            </span>
          </div>

          {testError && (
            <div
              role="alert"
              className="mt-2 rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-3 py-2 text-[10.5px] leading-relaxed text-danger-ink"
            >
              <span className="inline-flex items-start gap-1.5">
                <AlertTriangle size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                <span className="min-w-0 break-words">{testError}</span>
              </span>
            </div>
          )}

          {testResult && (
            <div className="mt-2">
              <ProbeResultCard probe={testResult.probe} />
            </div>
          )}
        </section>

        {serverError && (
          <div
            role="alert"
            className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
          >
            {serverError}
          </div>
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
        <span className="max-w-[42ch] text-[10px] leading-snug text-faint">
          {blockedReason ?? copy.footerNote}
        </span>
        <div className="flex items-center gap-2">
          <Button variant="ghost" onClick={onClose} disabled={savePending}>
            {copy.cancel}
          </Button>
          <Button
            variant="primary"
            loading={savePending}
            disabled={!canMutate || !selectedPlugin}
            title={blockedReason}
            onClick={save}
          >
            {savePending ? copy.saving : copy.save}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

/* ------------------------------------------------------------------ */
/* Plugin extension matrix                                             */
/* ------------------------------------------------------------------ */

function PluginMatrix({
  plugins,
  isPending,
  isError,
  error,
  onRetry,
}: {
  plugins: ServicePluginMetadata[];
  isPending: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 px-4 pb-3 pt-4">
        <div className="min-w-0">
          <div className="eyebrow">{copy.matrixEyebrow}</div>
          <h2 className="mt-1 text-[14px] font-semibold tracking-[-0.01em] text-ink">
            {copy.matrixTitle}
          </h2>
          <p className="mt-1 max-w-[82ch] text-[11px] leading-relaxed text-muted">
            {copy.matrixDesc}
          </p>
        </div>
        <Badge tone="accent" size="sm" mono>
          {formatInteger(plugins.length)} PLUGINS
        </Badge>
      </div>

      {isPending ? (
        <div className="border-t border-line p-4">
          <SkeletonRows rows={3} />
        </div>
      ) : isError ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3 text-[10.5px] text-danger-ink">
          <span>
            {copy.pluginLoadFailed} · {errorText(error)}
          </span>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            {copy.retry}
          </Button>
        </div>
      ) : plugins.length === 0 ? (
        <EmptyState
          compact
          icon={<Boxes size={15} strokeWidth={1.7} />}
          title={copy.matrixEmpty}
          description={copy.matrixEmptyHint}
        />
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="data-table">
            <thead>
              <tr>
                <th>{copy.colPlugin}</th>
                <th>{copy.colName}</th>
                <th>{copy.colCategory}</th>
                <th>{copy.colCapabilities}</th>
                <th className="text-right">{copy.colFields}</th>
              </tr>
            </thead>
            <tbody>
              {plugins.map((plugin) => {
                const required = plugin.config_schema.filter(
                  (spec) => spec.required,
                ).length;
                return (
                  <tr key={plugin.plugin_type}>
                    <td>
                      <span className="inline-flex items-center gap-2">
                        <span className="flex size-6 items-center justify-center rounded-[3px] border border-line bg-panel2 text-accent-ink">
                          <PluginIcon icon={plugin.icon} size={12} />
                        </span>
                        <span className="mono whitespace-nowrap text-[10.5px] text-ink">
                          {plugin.plugin_type}
                        </span>
                      </span>
                    </td>
                    <td>
                      <span className="block text-[11px] text-ink">
                        {plugin.display_name}
                      </span>
                      <span
                        className="block max-w-[46ch] truncate text-[9.5px] text-faint"
                        title={plugin.description}
                      >
                        {plugin.description}
                      </span>
                    </td>
                    <td>
                      <Badge tone="neutral" size="sm">
                        {plugin.category}
                      </Badge>
                    </td>
                    <td>
                      <span className="flex flex-wrap gap-1">
                        {plugin.capabilities.map((capability) => (
                          <span
                            key={capability}
                            className="mono rounded-[2px] border border-line bg-panel2 px-1 py-[1px] text-[8.5px] text-faint"
                          >
                            {capability}
                          </span>
                        ))}
                      </span>
                    </td>
                    <td className="whitespace-nowrap text-right">
                      <span className="tnum text-[11px] text-ink">
                        {formatInteger(plugin.config_schema.length)}
                      </span>
                      <span className="ml-1 text-[9.5px] text-faint">
                        {copy.requiredCount(required)}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="border-t border-line px-4 py-3">
        <div className="flex items-start gap-3 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_38%,transparent)] px-3 py-2.5">
          <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-[4px] border border-line bg-panel text-accent-ink">
            <Wrench size={13} strokeWidth={1.8} />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5 text-[11.5px] font-medium text-ink">
              <Sparkles size={11} strokeWidth={1.9} className="text-accent-ink" />
              {copy.devNoteTitle}
            </div>
            <p className="mt-1 max-w-[120ch] text-[10.5px] leading-relaxed text-muted">
              {copy.devNoteBefore}
              <code className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[9.5px] text-ink">
                {copy.devNotePath}
              </code>
              {copy.devNoteMiddle}
              <code className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[9.5px] text-ink">
                {copy.devNoteClass}
              </code>
              {copy.devNoteAfterClass}
              <code className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[9.5px] text-ink">
                {copy.devNoteSchema}
              </code>
              {copy.devNoteProbe}
              <code className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[9.5px] text-ink">
                {copy.devNoteProbeMethod}
              </code>
              {copy.devNoteRegister}
              <code className="mono rounded-[2px] border border-line bg-panel px-1 py-[1px] text-[9.5px] text-ink">
                {copy.devNoteRegistry}
              </code>
              {copy.devNoteAfterRegistry}
            </p>
            <div className="mt-2 flex flex-wrap gap-1">
              {copy.roadmap.map((item) => (
                <span
                  key={item}
                  className="mono inline-flex items-center gap-1 rounded-[2px] border border-dashed border-line-strong px-1.5 py-[2px] text-[9px] text-faint"
                >
                  <Plus size={8} strokeWidth={2} aria-hidden="true" />
                  {item}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                               */
/* ------------------------------------------------------------------ */

type EditorState =
  | { mode: 'create' }
  | { mode: 'edit'; service: ServiceItem }
  | null;

export default function ServicesHubPage() {
  const auth = useAuth();
  const { toast } = useToast();

  const servicesQuery = useServices();
  const pluginsQuery = useServicePlugins();
  const probeMutation = useProbeService();
  const probeAllMutation = useProbeAllServices();
  const updateMutation = useUpdateService();
  const deleteMutation = useDeleteService();

  const [pluginFilter, setPluginFilter] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [editor, setEditor] = useState<EditorState>(null);
  const [deleting, setDeleting] = useState<ServiceItem | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [lastProbeAllAt, setLastProbeAllAt] = useState<string | null>(null);

  const canAdmin = auth.hasPermission('admin.instances');
  const mutationsEnabled = auth.meta?.mutations_enabled !== false;
  const canMutate = canAdmin && mutationsEnabled;
  // Live probes are `mutation=False` on the BFF: the kill switch does not
  // gate them, but `admin.instances` still does.
  const canProbe = canAdmin;
  const writeBlockedReason = !canAdmin
    ? copy.adminOnly
    : !mutationsEnabled
      ? copy.mutationsDisabled
      : undefined;
  const probeBlockedReason = !canAdmin ? copy.probeBlocked : undefined;

  const services = servicesQuery.data?.items ?? [];
  const plugins = pluginsQuery.data?.items ?? [];
  const groups = servicesQuery.data?.groups ?? [];
  const summary = servicesQuery.data?.summary;

  const counts = useMemo(() => {
    const fallback = services.reduce(
      (accumulator, service) => {
        accumulator.total += 1;
        if (service.enabled) accumulator.enabled += 1;
        if (service.last_status === 'healthy') accumulator.healthy += 1;
        else if (service.last_status === 'warning') accumulator.warning += 1;
        else if (service.last_status === 'unhealthy') accumulator.unhealthy += 1;
        else accumulator.unreachable += 1;
        return accumulator;
      },
      {
        total: 0,
        enabled: 0,
        healthy: 0,
        warning: 0,
        unhealthy: 0,
        unreachable: 0,
      },
    );
    return summary ?? fallback;
  }, [services, summary]);

  const availabilitySample = useMemo(
    () =>
      services.filter(
        (service) =>
          typeof service.availability_pct === 'number' && service.probe_count > 0,
      ),
    [services],
  );

  const averageAvailability = useMemo(() => {
    if (availabilitySample.length === 0) return null;
    const probes = availabilitySample.reduce(
      (total, service) => total + service.probe_count,
      0,
    );
    if (probes <= 0) {
      const sum = availabilitySample.reduce(
        (total, service) => total + (service.availability_pct ?? 0),
        0,
      );
      return sum / availabilitySample.length;
    }
    const weighted = availabilitySample.reduce(
      (total, service) =>
        total + (service.availability_pct ?? 0) * service.probe_count,
      0,
    );
    return weighted / probes;
  }, [availabilitySample]);

  const query = search.trim().toLowerCase();
  const filteredServices = useMemo(() => {
    return services.filter((service) => {
      if (pluginFilter !== 'all' && service.plugin_type !== pluginFilter) return false;
      if (!query) return true;
      const haystack = [
        service.name,
        service.group_name,
        service.plugin_type,
        service.plugin_display_name,
        service.category,
        service.description,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [services, pluginFilter, query]);

  const pluginCounts = useMemo(() => {
    const countsByType = new Map<string, number>();
    for (const service of services) {
      countsByType.set(
        service.plugin_type,
        (countsByType.get(service.plugin_type) ?? 0) + 1,
      );
    }
    return countsByType;
  }, [services]);

  const canCreate = canMutate && plugins.length > 0;
  const pluginBlockedReason = pluginsQuery.isPending
    ? copy.pluginLoading
    : pluginsQuery.isError
      ? copy.pluginLoadFailed
      : plugins.length === 0
        ? copy.noPlugins
        : undefined;

  const failingCount = counts.unhealthy + counts.unreachable;
  const availabilityText =
    averageAvailability === null ? '—' : formatPercent(averageAvailability, 2);
  const sortedPlugins = useMemo(
    () => [...plugins].sort((a, b) => a.category.localeCompare(b.category)),
    [plugins],
  );

  const runProbeAll = () => {
    if (!canProbe) return;
    if (counts.enabled === 0) {
      toast({ title: copy.noEnabled, variant: 'info' });
      return;
    }
    probeAllMutation.mutate(undefined, {
      onSuccess: (result) => {
        setLastProbeAllAt(result.as_of);
        const healthy = result.by_status.healthy ?? 0;
        const warning = result.by_status.warning ?? 0;
        const failing =
          (result.by_status.unhealthy ?? 0) + (result.by_status.unreachable ?? 0);
        const partial = failing > 0 || result.errors > 0;
        toast({
          title: partial ? copy.probeAllPartial : copy.probeAllDone,
          description: `已巡检 ${formatInteger(result.checked)} 个服务 · 正常 ${formatInteger(healthy)} · 告警 ${formatInteger(warning)} · 异常/不可达 ${formatInteger(failing)}${
            result.errors > 0 ? ` · 请求失败 ${formatInteger(result.errors)}` : ''
          }`,
          variant: partial ? 'warning' : 'success',
        });
      },
      onError: (error) =>
        toast({
          title: copy.probeAllFailed,
          description: errorText(error),
          variant: 'error',
        }),
    });
  };

  const runProbe = (service: ServiceItem) => {
    probeMutation.mutate(service.id, {
      onSuccess: (response) => {
        const status = response.probe.status;
        toast({
          title: copy.probeDone,
          description: `${service.name} · ${serviceStatusLabel(status)} · ${formatDurationMs(response.probe.latency_ms)}`,
          variant:
            status === 'healthy'
              ? 'success'
              : status === 'warning'
                ? 'warning'
                : 'error',
        });
      },
      onError: (error) =>
        toast({
          title: copy.probeFailed,
          description: `${service.name} · ${errorText(error)}`,
          variant: 'error',
        }),
    });
  };

  const toggleService = (service: ServiceItem) => {
    updateMutation.mutate(
      { id: service.id, body: { enabled: !service.enabled } },
      {
        onSuccess: (response) => {
          toast({
            title: copy.toggleDone,
            description: `${response.item.name} · ${response.item.enabled ? copy.enabled : copy.disabled}`,
            variant: 'success',
          });
        },
        onError: (error) =>
          toast({
            title: copy.toggleFailed,
            description: `${service.name} · ${errorText(error)}`,
            variant: 'error',
          }),
      },
    );
  };

  const confirmDelete = () => {
    if (!deleting) return;
    setDeleteError(null);
    deleteMutation.mutate(deleting.id, {
      onSuccess: (response) => {
        if (!response.ok) {
          setDeleteError(copy.deleteFailed);
          return;
        }
        toast({
          title: copy.deleted,
          description: deleting.name,
          variant: 'success',
        });
        if (expandedId === deleting.id) setExpandedId(null);
        setDeleting(null);
      },
      onError: (error) => setDeleteError(errorText(error)),
    });
  };

  const openEditor = (next: EditorState) => {
    setEditor(next);
  };

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{copy.title}</h1>
          <p className="page-desc">{copy.subtitle}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <Badge tone="accent" size="sm" dot>
              {copy.platformPlugins(plugins.length)}
            </Badge>
            <Badge tone="neutral" size="sm" mono>
              PLUGIN ARCHITECTURE
            </Badge>
            <Badge tone="neutral" size="sm" mono>
              24H AVAILABILITY
            </Badge>
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            loading={probeAllMutation.isPending}
            disabled={
              !canProbe || counts.enabled === 0 || probeAllMutation.isPending
            }
            title={
              probeBlockedReason ??
              (counts.enabled === 0
                ? copy.noEnabled
                : copy.probeAllTitle(counts.enabled))
            }
            leadingIcon={
              probeAllMutation.isPending ? undefined : (
                <RefreshCw size={12} strokeWidth={1.9} />
              )
            }
            onClick={runProbeAll}
          >
            {probeAllMutation.isPending ? copy.probingAll : copy.probeAll}
          </Button>
          <Button
            variant="primary"
            leadingIcon={<Plus size={13} strokeWidth={2} />}
            disabled={!canCreate}
            title={writeBlockedReason ?? pluginBlockedReason}
            onClick={() => openEditor({ mode: 'create' })}
          >
            {copy.add}
          </Button>
        </div>
      </div>

      {servicesQuery.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-[94px] w-full" />
          <Skeleton className="h-[48px] w-full" />
          <Skeleton className="h-[280px] w-full" />
          <Skeleton className="h-[280px] w-full" />
        </div>
      ) : servicesQuery.isError ? (
        <Card>
          <EmptyState
            icon={<AlertTriangle size={16} strokeWidth={1.7} />}
            title={copy.loadFailed}
            description={errorText(servicesQuery.error)}
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => void servicesQuery.refetch()}
              >
                {copy.retry}
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="space-y-4">
          <Card className="overflow-hidden">
            <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-3 xl:grid-cols-5">
              <KpiCell
                label={copy.summaryTotal}
                value={formatInteger(counts.total)}
                hint={copy.summaryEnabled(counts.enabled)}
                icon={<Layers size={12} strokeWidth={1.8} />}
              />
              <KpiCell
                label={copy.summaryHealthy}
                value={formatInteger(counts.healthy)}
                hint={`占比 ${formatPercent(
                  counts.total > 0 ? (counts.healthy / counts.total) * 100 : null,
                  0,
                )}`}
                color="var(--ok-ink)"
                icon={<Activity size={12} strokeWidth={1.8} />}
              />
              <KpiCell
                label={copy.summaryWarning}
                value={formatInteger(counts.warning)}
                hint="需要关注"
                color="var(--warn-ink)"
                icon={<AlertTriangle size={12} strokeWidth={1.8} />}
              />
              <KpiCell
                label={copy.summaryFailing}
                value={formatInteger(failingCount)}
                hint={copy.summaryFailingHint(counts.unhealthy, counts.unreachable)}
                color={failingCount > 0 ? 'var(--danger-ink)' : 'var(--text-faint)'}
                icon={<ShieldAlert size={12} strokeWidth={1.8} />}
              />
              <div className="min-w-0 bg-panel px-4 py-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="eyebrow truncate">{copy.summaryAvailability}</span>
                  <Gauge
                    size={12}
                    strokeWidth={1.8}
                    aria-hidden="true"
                    className="shrink-0 text-faint"
                  />
                </div>
                <div
                  className="tnum mt-1.5 text-[24px] font-medium leading-none tracking-[-0.02em]"
                  style={{ color: availabilityColor(averageAvailability) }}
                >
                  {availabilityText}
                </div>
                <div className="mt-2 h-[3px] w-full overflow-hidden rounded-full bg-[var(--track)]">
                  <div
                    className="h-full rounded-full"
                    style={{
                      width: `${clamp(averageAvailability ?? 0, 0, 100)}%`,
                      backgroundColor: availabilityColor(averageAvailability),
                    }}
                  />
                </div>
                <div className="mt-1.5 truncate text-[9.5px] text-faint">
                  {copy.summaryAvailabilityHint(availabilitySample.length)}
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-1.5 text-[9.5px] text-faint">
              <span className="inline-flex items-center gap-1.5">
                <Sparkles size={10} strokeWidth={1.9} aria-hidden="true" />
                {copy.platformFoot}
              </span>
              {lastProbeAllAt && (
                <span className="mono">
                  {copy.lastProbeAll} ·{' '}
                  {formatDateTime(lastProbeAllAt, { includeZone: true })}
                </span>
              )}
            </div>
          </Card>

          <Card className="flex flex-wrap items-center gap-2 px-3 py-2.5">
            <span className="inline-flex shrink-0 items-center gap-1.5 text-[10px] text-faint">
              <ListFilter size={11} strokeWidth={1.9} aria-hidden="true" />
              {copy.filterLabel}
            </span>
            <div
              className="flex flex-wrap items-center gap-1.5"
              role="group"
              aria-label={copy.filterLabel}
            >
              <button
                type="button"
                aria-pressed={pluginFilter === 'all'}
                onClick={() => setPluginFilter('all')}
                className={cn(
                  'inline-flex h-6 items-center gap-1.5 rounded-[3px] border px-2 text-[11px] transition-colors duration-[140ms]',
                  pluginFilter === 'all'
                    ? 'border-[color-mix(in_srgb,var(--accent)_36%,transparent)] bg-accent-soft text-accent-ink'
                    : 'border-line bg-panel2 text-muted hover:border-line-strong hover:text-ink',
                )}
              >
                {copy.filterAll}
                <span
                  className={cn(
                    'mono tnum text-[9px]',
                    pluginFilter === 'all' ? 'text-accent-ink' : 'text-faint',
                  )}
                >
                  {formatInteger(services.length)}
                </span>
              </button>
              {plugins.map((plugin) => {
                const active = pluginFilter === plugin.plugin_type;
                const pluginCount = pluginCounts.get(plugin.plugin_type) ?? 0;
                return (
                  <button
                    key={plugin.plugin_type}
                    type="button"
                    aria-pressed={active}
                    aria-label={`${plugin.display_name} · ${plugin.plugin_type}`}
                    onClick={() => setPluginFilter(plugin.plugin_type)}
                    title={`${plugin.plugin_type} · ${plugin.description}`}
                    className={cn(
                      'inline-flex h-6 items-center gap-1.5 rounded-[3px] border px-2 text-[11px] transition-colors duration-[140ms]',
                      active
                        ? 'border-[color-mix(in_srgb,var(--accent)_36%,transparent)] bg-accent-soft text-accent-ink'
                        : 'border-line bg-panel2 text-muted hover:border-line-strong hover:text-ink',
                    )}
                  >
                    <PluginIcon icon={plugin.icon} size={10} />
                    {plugin.display_name}
                    <span
                      className={cn(
                        'mono tnum text-[9px]',
                        active ? 'text-accent-ink' : 'text-faint',
                      )}
                    >
                      {formatInteger(pluginCount)}
                    </span>
                  </button>
                );
              })}
            </div>

            <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-2 sm:flex-none">
              <Input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={copy.searchPlaceholder}
                aria-label={copy.searchAria}
                leading={<Search size={12} strokeWidth={1.9} />}
                containerClassName="w-full sm:w-[250px]"
                autoComplete="off"
              />
              <Button
                variant="ghost"
                size="icon"
                aria-label={copy.refresh}
                title={copy.refresh}
                loading={servicesQuery.isFetching}
                onClick={() => void servicesQuery.refetch()}
              >
                {servicesQuery.isFetching ? null : (
                  <RefreshCw size={12} strokeWidth={1.9} />
                )}
              </Button>
            </div>
          </Card>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-faint">
            <span className="inline-flex items-center gap-1.5">
              <Server size={10} strokeWidth={1.8} aria-hidden="true" />
              SERVICE REGISTRY · 监控服务
            </span>
            <span className="mono">
              {copy.totalFiltered(filteredServices.length, services.length)}
            </span>
          </div>

          {services.length === 0 ? (
            <Card>
              <EmptyState
                icon={<Server size={16} strokeWidth={1.7} />}
                title={copy.emptyTitle}
                description={copy.emptyHint}
                action={
                  canCreate ? (
                    <Button
                      variant="primary"
                      size="sm"
                      leadingIcon={<Plus size={12} strokeWidth={2} />}
                      onClick={() => openEditor({ mode: 'create' })}
                    >
                      {copy.emptyCta}
                    </Button>
                  ) : undefined
                }
              />
            </Card>
          ) : filteredServices.length === 0 ? (
            <Card>
              <EmptyState
                compact
                icon={<Search size={15} strokeWidth={1.7} />}
                title={copy.filteredEmpty}
                description={copy.filteredEmptyHint}
                action={
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      setSearch('');
                      setPluginFilter('all');
                    }}
                  >
                    {copy.filterAll}
                  </Button>
                }
              />
            </Card>
          ) : (
            <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
              {filteredServices.map((service) => (
                <ServiceCard
                  key={service.id}
                  service={service}
                  expanded={expandedId === service.id}
                  probing={
                    probeMutation.isPending &&
                    probeMutation.variables === service.id
                  }
                  toggling={
                    updateMutation.isPending &&
                    updateMutation.variables?.id === service.id
                  }
                  canProbe={canProbe}
                  canMutate={canMutate}
                  probeBlockedReason={probeBlockedReason}
                  writeBlockedReason={writeBlockedReason}
                  onProbe={() => runProbe(service)}
                  onToggle={() => toggleService(service)}
                  onEdit={() => openEditor({ mode: 'edit', service })}
                  onDelete={() => {
                    setDeleteError(null);
                    setDeleting(service);
                  }}
                  onToggleHistory={() =>
                    setExpandedId((previous) =>
                      previous === service.id ? null : service.id,
                    )
                  }
                />
              ))}
            </div>
          )}
        </div>
      )}

      <div className="mt-5">
        <PluginMatrix
          plugins={sortedPlugins}
          isPending={pluginsQuery.isPending}
          isError={pluginsQuery.isError}
          error={pluginsQuery.error}
          onRetry={() => void pluginsQuery.refetch()}
        />
      </div>

      {editor && (
        <ServiceEditorDialog
          key={editor.mode === 'edit' ? `edit-${editor.service.id}` : 'create'}
          mode={editor.mode}
          service={editor.mode === 'edit' ? editor.service : null}
          plugins={plugins}
          pluginsLoading={pluginsQuery.isPending}
          pluginsError={
            pluginsQuery.isError ? errorText(pluginsQuery.error) : null
          }
          groups={groups}
          canTest={canAdmin}
          canMutate={canMutate}
          blockedReason={writeBlockedReason}
          onClose={() => setEditor(null)}
        />
      )}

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
                { label: 'ID', value: String(deleting.id), mono: true },
                {
                  label: copy.pluginSection,
                  value: deleting.plugin_display_name ?? deleting.plugin_type,
                },
                { label: copy.formGroup, value: deleting.group_name },
                {
                  label: '状态',
                  value: `${serviceStatusLabel(deleting.last_status)} · ${
                    deleting.enabled ? copy.enabled : copy.disabled
                  }`,
                  tone:
                    deleting.last_status == null
                      ? 'default'
                      : deleting.last_status === 'healthy'
                        ? 'default'
                        : deleting.last_status === 'warning'
                          ? 'warn'
                          : 'danger',
                },
                {
                  label: copy.formInterval,
                  value: `${formatInteger(deleting.poll_interval_s)}s`,
                  mono: true,
                },
              ]
            : []
        }
        consequences={[
          copy.deleteConsequence1,
          copy.deleteConsequence2,
          copy.deleteConsequence3,
        ]}
        confirmLabel={copy.deleteConfirm}
        destructive
        isPending={deleteMutation.isPending}
        error={deleteError}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
