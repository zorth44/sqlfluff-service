import { useId, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  DatabaseZap,
  Eye,
  EyeOff,
  Info,
  Link2,
  Pencil,
  PlugZap,
  Plus,
  RefreshCw,
  ShieldAlert,
  Trash2,
  XCircle,
  Zap,
} from 'lucide-react';
import type {
  DatasourceActiveStatus,
  DatasourceCreateRequest,
  DatasourceDbType,
  DatasourcePublic,
  DatasourceReloadResult,
  DatasourceTestRequest,
  DatasourceTestResult,
  DatasourceUpdateRequest,
} from '@/api/types';
import {
  useActivateDatasource,
  useCreateDatasource,
  useDatasources,
  useDeleteDatasource,
  useTestDatasource,
  useUpdateDatasource,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';
import { formatInteger } from '@/lib/format';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast, type ToastOptions } from '@/components/ui/Toast';
import { ConfirmActionDialog } from '@/components/overlays/ConfirmActionDialog';

/** Must mirror `datasource_service.SOURCE_TABLES` exactly. */
const DATASOURCE_TABLES = [
  'linting_jobs',
  'linting_tasks',
  'linting_violations',
  'rule_definitions',
  'worker_registry',
] as const;

const copy = {
  eyebrow: 'INTEGRATION · DATASOURCE',
  add: '添加数据源',
  refresh: '刷新',
  activeEyebrow: 'ACTIVE · 当前业务数据源',
  unconfiguredTitle: '尚未配置业务数据源',
  connected: '已连接',
  disconnected: '未连接',
  unconfigured: '未配置',
  retest: '重新测试',
  retesting: '测试中…',
  dialect: '方言',
  activeId: 'active_id',
  maskedUrl: '连接串（已脱敏）',
  notConfiguredHint: '添加 MySQL 数据源后将热生效，无需重启容器。',
  profilesEyebrow: 'PROFILES · 已保存配置',
  profilesTitle: '数据源档案',
  profilesDesc: '生产库、测试库与备库可并存；切换启用会热重载并重新采集读模型数据。',
  emptyTitle: '尚未保存任何数据源',
  emptyHint: '添加第一个 MySQL 数据源，控制台将自动连接并校验五张核心表。',
  addFirst: '添加第一个数据源',
  loadFailed: '数据源列表加载失败',
  retry: '重试',
  current: '当前启用',
  inactive: '未启用',
  activate: '切换启用',
  activating: '切换中…',
  test: '测试连接',
  testing: '测试中…',
  edit: '编辑',
  delete: '删除',
  lastTested: '最近测试',
  neverTested: '尚未测试',
  lastOk: '上次测试正常',
  lastError: '上次测试失败',
  rawMode: '完整连接串（DSN）',
  adminOnly: '仅管理员可管理数据源（admin.instances）',
  mutationsDisabled: '写操作已被运维开关禁用',
  createTitle: '添加数据源',
  editTitle: '编辑数据源',
  createEyebrow: 'NEW DATASOURCE',
  editEyebrow: 'EDIT DATASOURCE',
  formName: '数据源名称',
  formNamePlaceholder: '如 生产库 / 测试库 / 备库',
  tabStructured: '结构化配置',
  tabDsn: '完整连接串 (DSN)',
  recommended: '推荐',
  dbType: '数据源类型',
  dbTypeHint: 'MySQL 使用主机与端口；SQLite 使用数据库文件路径。',
  mysql: 'MySQL',
  sqlite: 'SQLite',
  host: '主机 IP / 域名 / 容器名',
  hostPlaceholder: '10.20.30.40 或 mysql-prod',
  port: '端口',
  portPlaceholder: '3306',
  username: '用户名',
  usernamePlaceholder: 'sqlfluff_ro',
  password: '密码',
  passwordPlaceholder: '数据库密码',
  passwordKeepPlaceholder: '留空保持已保存密码不变',
  passwordHint: '支持 @ ! # 等特殊字符，系统自动编码。',
  passwordKeepHint: '留空保持已保存密码不变；支持 @ ! # 等特殊字符，系统自动编码。',
  databaseName: '数据库名',
  databaseNamePlaceholder: 'sqlfluff',
  sqlitePath: '数据库文件路径',
  sqlitePathPlaceholder: '/data/sqlfluff.db',
  sqlitePathHint: '容器内可访问的 SQLite 文件路径。',
  rawUrl: '完整连接串 (DSN)',
  rawUrlPlaceholder: 'mysql://user:pass@10.20.30.40:3306/sqlfluff',
  rawUrlKeepPlaceholder: '留空保持已保存连接串不变',
  rawUrlHint: '支持 mysql://、mariadb:// 与 sqlite:///；密码中的特殊字符保持原样。',
  activateLabel: '保存后立即启用（热生效，无需重启容器）',
  activateHint: '切换数据源会清空并重新采集读模型；已保存的旧数据不会混用。',
  editActivateNote: '保存后若该数据源当前处于启用状态，将自动热重载；否则保持原状。',
  editDsnNote: '连接串不会回显；留空表示保持已保存连接串与密码不变。',
  editPasswordNote: '原连接串中的密码已保存；如结构化连接需要不同密码，请重新输入。',
  testBeforeSave: '保存前可先验证主机、账号与五张核心表。',
  testNeedHost: '请先填写主机与数据库名，再测试连接。',
  testNeedDatabase: '请先填写数据库文件路径，再测试连接。',
  testNeedDsn: '请先填写完整连接串，再测试连接。',
  testPort: '端口需为 1–65535 的整数。',
  testDone: '连接测试完成',
  testFailed: '连接测试失败',
  connectSuccess: '连接成功',
  connectFailed: '连接失败',
  connectFailedHint: '请检查主机 / 端口、账号密码与数据库名，并确认控制台容器可访问该地址。',
  schemaReady: '五表就绪',
  schemaMissing: (n: number) => `缺少 ${n} 张表`,
  tableMissing: '缺表',
  duration: '耗时',
  nameRequired: '请输入数据源名称。',
  nameTooLong: '名称最多 255 个字符。',
  hostRequired: '请输入主机 IP、域名或容器名。',
  portInvalid: '端口需为 1–65535 的整数。',
  databaseRequired: '请输入数据库名。',
  sqliteRequired: '请输入 SQLite 数据库文件路径。',
  rawRequired: '请输入完整连接串。',
  rawInvalid: '连接串需包含协议，如 mysql:// 或 sqlite:///。',
  save: '保存',
  saving: '保存中…',
  cancel: '取消',
  createFailed: '创建数据源失败',
  updateFailed: '更新数据源失败',
  created: '数据源已创建',
  updated: '数据源已保存',
  saved: '已保存',
  savedInactive: '未启用；可在列表中切换启用。',
  activateDone: '已切换并热重载',
  activateFailed: '切换数据源失败',
  activateUnavailable: '已切换，但连接不可用',
  reloadDone: '数据源已热重载',
  reloadInactive: '数据源已保存，但未启用',
  clearedTables: (n: number) => `已清空 ${n} 行派生数据`,
  deleteTitle: (name: string) => `删除数据源「${name}」`,
  deleteDescription: '删除后该连接配置将永久移除。',
  deleteConsequence1: '从数据源档案与切换列表中移除该配置。',
  deleteConsequence2: '若它是当前启用数据源，控制台将失去业务数据源连接。',
  deleteConsequence3: '读模型中最近一次同步的数据会保留，直到下次配置数据源。',
  deleteConfirm: '删除数据源',
  deleted: '数据源已删除',
  deleteFailed: '删除数据源失败',
  activeDeleteNote: '该数据源当前启用。',
  unknown: '未知',
} as const;

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

type ConnState = 'connected' | 'disconnected' | 'unconfigured';

const CONN_META: Record<ConnState, { label: string; tone: BadgeTone; color: string }> = {
  connected: { label: copy.connected, tone: 'ok', color: 'var(--ok)' },
  disconnected: { label: copy.disconnected, tone: 'warn', color: 'var(--warn)' },
  unconfigured: { label: copy.unconfigured, tone: 'neutral', color: 'var(--accent)' },
};

type FormMode = 'structured' | 'dsn';
type FormField = 'name' | 'host' | 'port' | 'databaseName' | 'rawUrl';

interface FormState {
  name: string;
  dbType: DatasourceDbType;
  host: string;
  port: string;
  username: string;
  password: string;
  databaseName: string;
  rawUrl: string;
  activate: boolean;
}

type DialogState =
  | { mode: 'create' }
  | { mode: 'edit'; datasource: DatasourcePublic }
  | null;

const EMPTY_FORM: FormState = {
  name: '',
  dbType: 'mysql',
  host: '',
  port: '3306',
  username: '',
  password: '',
  databaseName: '',
  rawUrl: '',
  activate: true,
};

function connectionState(status: DatasourceActiveStatus | undefined): ConnState {
  if (!status?.configured) return 'unconfigured';
  return status.available ? 'connected' : 'disconnected';
}

function dialectLabel(dialect: string | null | undefined): string {
  if (!dialect || dialect === 'none') return '—';
  if (dialect === 'mysql') return 'MySQL';
  if (dialect === 'sqlite') return 'SQLite';
  return dialect;
}

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    if (error.message && error.message !== error.code) return error.message;
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function cardDotColor(datasource: DatasourcePublic, active: DatasourceActiveStatus | undefined): string {
  if (datasource.is_active) return connectionState(active) === 'connected' ? 'var(--ok)' : 'var(--warn)';
  if (datasource.last_status === 'ok') return 'var(--ok)';
  if (datasource.last_status === 'error') return 'var(--danger)';
  return 'var(--text-faint)';
}

function endpointLabel(datasource: DatasourcePublic): string {
  if (datasource.db_type === 'sqlite') {
    return datasource.database_name ?? datasource.masked_url ?? '—';
  }
  if (datasource.uses_raw_url) return copy.rawMode;
  return `${datasource.host ?? '—'}:${datasource.port ?? 3306} / ${datasource.database_name ?? '—'}`;
}

function lastTestMeta(datasource: DatasourcePublic): { label: string; tone: BadgeTone } {
  if (datasource.last_status === 'ok') return { label: copy.lastOk, tone: 'ok' };
  if (datasource.last_status === 'error') return { label: copy.lastError, tone: 'danger' };
  return { label: copy.neverTested, tone: 'muted' };
}

function clearedRows(reload: DatasourceReloadResult): number {
  return Object.values(reload.cleared ?? {}).reduce((sum, count) => sum + count, 0);
}

function reloadToast(
  reload: DatasourceReloadResult | null,
  name: string,
  savedTitle: string,
): ToastOptions {
  if (!reload) {
    return {
      title: savedTitle,
      description: `${name} · ${copy.savedInactive}`,
      variant: 'success',
    };
  }
  if (reload.configured && reload.available) {
    const cleared = clearedRows(reload);
    return {
      title: copy.reloadDone,
      description: `${name} · ${dialectLabel(reload.dialect)}${cleared > 0 ? ` · ${copy.clearedTables(cleared)}` : ''}`,
      variant: 'success',
    };
  }
  if (reload.configured) {
    return {
      title: copy.activateUnavailable,
      description: reload.error ?? copy.connectFailedHint,
      variant: 'warning',
    };
  }
  return {
    title: copy.reloadInactive,
    description: reload.error ?? copy.connectFailedHint,
    variant: 'error',
  };
}

function validateForm(
  mode: FormMode,
  form: FormState,
  editing: DatasourcePublic | null,
): Partial<Record<FormField, string>> {
  const errors: Partial<Record<FormField, string>> = {};
  const name = form.name.trim();
  if (!name) errors.name = copy.nameRequired;
  else if (name.length > 255) errors.name = copy.nameTooLong;

  if (mode === 'dsn') {
    const raw = form.rawUrl.trim();
    if (!raw) {
      if (!editing?.uses_raw_url) errors.rawUrl = copy.rawRequired;
    } else if (!raw.includes('://')) {
      errors.rawUrl = copy.rawInvalid;
    }
    return errors;
  }

  if (form.dbType === 'sqlite') {
    if (!form.databaseName.trim()) errors.databaseName = copy.sqliteRequired;
    return errors;
  }

  if (!form.host.trim()) errors.host = copy.hostRequired;
  const port = Number(form.port);
  if (!form.port.trim() || !Number.isInteger(port) || port < 1 || port > 65535) {
    errors.port = copy.portInvalid;
  }
  if (!form.databaseName.trim()) errors.databaseName = copy.databaseRequired;
  return errors;
}

function createPayload(form: FormState, mode: FormMode): DatasourceCreateRequest {
  const name = form.name.trim();
  if (mode === 'dsn') {
    const rawUrl = form.rawUrl.trim();
    return {
      name,
      db_type: rawUrl.toLowerCase().startsWith('sqlite') ? 'sqlite' : 'mysql',
      raw_url: rawUrl,
      activate: form.activate,
    };
  }
  if (form.dbType === 'sqlite') {
    return {
      name,
      db_type: 'sqlite',
      database_name: form.databaseName.trim(),
      activate: form.activate,
    };
  }
  return {
    name,
    db_type: 'mysql',
    host: form.host.trim(),
    port: Number(form.port) || 3306,
    username: form.username.trim() || null,
    password: form.password || null,
    database_name: form.databaseName.trim(),
    activate: form.activate,
  };
}

function updatePayload(
  form: FormState,
  mode: FormMode,
  editing: DatasourcePublic,
): DatasourceUpdateRequest {
  const name = form.name.trim();
  if (mode === 'dsn') {
    const body: DatasourceUpdateRequest = { name };
    const rawUrl = form.rawUrl.trim();
    if (rawUrl) {
      body.raw_url = rawUrl;
      body.db_type = rawUrl.toLowerCase().startsWith('sqlite') ? 'sqlite' : 'mysql';
    }
    return body;
  }
  if (form.dbType === 'sqlite') {
    return {
      name,
      db_type: 'sqlite',
      host: null,
      port: 3306,
      username: null,
      database_name: form.databaseName.trim(),
      raw_url: null,
    };
  }
  const body: DatasourceUpdateRequest = {
    name,
    db_type: 'mysql',
    host: form.host.trim(),
    port: Number(form.port) || 3306,
    username: form.username.trim() || null,
    database_name: form.databaseName.trim(),
    raw_url: editing.uses_raw_url ? null : undefined,
  };
  if (form.password) body.password = form.password;
  return body;
}

type TestPayloadResult =
  | { ok: true; payload: DatasourceTestRequest }
  | { ok: false; message: string };

function buildTestPayload(
  mode: FormMode,
  form: FormState,
  editing: DatasourcePublic | null,
): TestPayloadResult {
  const base: DatasourceTestRequest = editing ? { datasource_id: editing.id } : {};
  if (mode === 'dsn') {
    const rawUrl = form.rawUrl.trim();
    if (rawUrl) {
      return {
        ok: true,
        payload: {
          ...base,
          raw_url: rawUrl,
          db_type: rawUrl.toLowerCase().startsWith('sqlite') ? 'sqlite' : 'mysql',
        },
      };
    }
    if (editing?.uses_raw_url) return { ok: true, payload: base };
    return { ok: false, message: copy.testNeedDsn };
  }

  if (form.dbType === 'sqlite') {
    if (!form.databaseName.trim()) return { ok: false, message: copy.testNeedDatabase };
    return {
      ok: true,
      payload: {
        ...base,
        db_type: 'sqlite',
        host: null,
        port: 3306,
        username: null,
        database_name: form.databaseName.trim(),
        raw_url: null,
      },
    };
  }

  if (!form.host.trim() || !form.databaseName.trim()) {
    return { ok: false, message: copy.testNeedHost };
  }
  const port = Number(form.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    return { ok: false, message: copy.testPort };
  }
  return {
    ok: true,
    payload: {
      ...base,
      db_type: 'mysql',
      host: form.host.trim(),
      port,
      username: form.username.trim() || null,
      password: form.password || null,
      database_name: form.databaseName.trim(),
      raw_url: editing?.uses_raw_url ? null : undefined,
    },
  };
}

/* ------------------------------------------------------------------ */
/* Diagnostic panel                                                    */
/* ------------------------------------------------------------------ */

function DatasourceDiagnostic({ result }: { result: DatasourceTestResult }) {
  if (!result.ok) {
    return (
      <div
        role="alert"
        className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-[color-mix(in_srgb,var(--danger)_6%,transparent)] px-3 py-2.5"
      >
        <div className="flex items-start gap-2">
          <XCircle size={13} strokeWidth={1.9} className="mt-0.5 shrink-0 text-danger-ink" />
          <div className="min-w-0">
            <div className="text-[11px] font-medium text-danger-ink">
              {copy.connectFailed} · {copy.duration} {formatInteger(result.duration_ms)}ms
            </div>
            <div className="mono mt-1 whitespace-pre-wrap break-words text-[10.5px] leading-relaxed text-danger-ink">
              {result.error ?? result.message}
            </div>
            <div className="mt-1.5 text-[10px] leading-relaxed text-muted">{copy.connectFailedHint}</div>
          </div>
        </div>
      </div>
    );
  }

  const incomplete = result.missing_tables.length > 0 || !result.schema_ready;
  const accent = incomplete ? 'var(--warn)' : 'var(--ok)';
  const statusLabel = result.server_version
    ? `${dialectLabel(result.dialect)} ${result.server_version}`
    : dialectLabel(result.dialect);

  return (
    <div
      className={cn(
        'overflow-hidden rounded-[4px] border',
        incomplete
          ? 'border-[color-mix(in_srgb,var(--warn)_32%,transparent)]'
          : 'border-[color-mix(in_srgb,var(--ok)_30%,transparent)]',
      )}
    >
      <div
        className="flex flex-wrap items-center gap-2 px-3 py-2"
        style={{ backgroundColor: `color-mix(in srgb, ${accent} 7%, transparent)` }}
      >
        <CheckCircle2
          size={13}
          strokeWidth={1.9}
          className={cn('shrink-0', incomplete ? 'text-warn-ink' : 'text-ok-ink')}
        />
        <span
          className={cn(
            'text-[11px] font-medium',
            incomplete ? 'text-warn-ink' : 'text-ok-ink',
          )}
        >
          {copy.connectSuccess} · {statusLabel} · {copy.duration} {formatInteger(result.duration_ms)}ms
        </span>
        <span className="ml-auto">
          <Badge tone={incomplete ? 'warn' : 'ok'} size="sm">
            {incomplete ? copy.schemaMissing(result.missing_tables.length) : copy.schemaReady}
          </Badge>
        </span>
      </div>

      <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-5">
        {DATASOURCE_TABLES.map((table) => {
          const missing = result.missing_tables.includes(table);
          const count = result.tables[table] ?? null;
          return (
            <div key={table} className="min-w-0 bg-panel px-2.5 py-2">
              <div className="mono truncate text-[9px] text-faint" title={table}>
                {table}
              </div>
              <div
                className={cn(
                  'tnum mt-1 text-[13px] font-medium leading-none',
                  missing ? 'text-danger-ink' : 'text-ink',
                )}
              >
                {missing ? copy.tableMissing : formatInteger(count)}
              </div>
            </div>
          );
        })}
      </div>

      {incomplete && result.message && (
        <div className="border-t border-line px-3 py-1.5 text-[10px] leading-relaxed text-warn-ink">
          {result.message}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Page                                                                */
/* ------------------------------------------------------------------ */

export default function DatasourcesPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const datasourcesQuery = useDatasources();
  const createMutation = useCreateDatasource();
  const updateMutation = useUpdateDatasource();
  const deleteMutation = useDeleteDatasource();
  const activateMutation = useActivateDatasource();
  const testMutation = useTestDatasource();
  const modalTestMutation = useTestDatasource();
  const titleId = useId();

  const [dialog, setDialog] = useState<DialogState>(null);
  const [formMode, setFormMode] = useState<FormMode>('structured');
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<FormField, string>>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [modalTestResult, setModalTestResult] = useState<DatasourceTestResult | null>(null);
  const [modalTestError, setModalTestError] = useState<string | null>(null);
  const [diagnostics, setDiagnostics] = useState<Record<number, DatasourceTestResult>>({});
  const [deleting, setDeleting] = useState<DatasourcePublic | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const canAdmin = auth.hasPermission('admin.instances');
  const mutationsEnabled = auth.meta?.mutations_enabled !== false;
  const canMutate = canAdmin && mutationsEnabled;
  // `/datasources/test` is a read-only POST (mutation=False) and stays
  // available to admins even when the mutation kill switch is off.
  const canTest = canAdmin;
  const blockedReason = !canAdmin ? copy.adminOnly : !mutationsEnabled ? copy.mutationsDisabled : undefined;
  const testBlockedReason = !canAdmin ? copy.adminOnly : undefined;

  const items = datasourcesQuery.data?.items ?? [];
  const activeStatus = datasourcesQuery.data?.active_status;
  const activeDatasource = useMemo(
    () => items.find((item) => item.id === activeStatus?.active_id) ?? null,
    [items, activeStatus?.active_id],
  );
  const activeState = connectionState(activeStatus);
  const activeMeta = CONN_META[activeState];
  const modalPending = createMutation.isPending || updateMutation.isPending;

  /* -- dialog ------------------------------------------------------ */

  const resetModal = () => {
    setForm(EMPTY_FORM);
    setFormMode('structured');
    setShowPassword(false);
    setFieldErrors({});
    setServerError(null);
    setModalTestResult(null);
    setModalTestError(null);
  };

  const openCreate = () => {
    resetModal();
    setDialog({ mode: 'create' });
  };

  const openEdit = (datasource: DatasourcePublic) => {
    resetModal();
    setFormMode(datasource.uses_raw_url ? 'dsn' : 'structured');
    setForm({
      name: datasource.name,
      dbType: datasource.db_type === 'sqlite' ? 'sqlite' : 'mysql',
      host: datasource.host ?? '',
      port: String(datasource.port ?? 3306),
      username: datasource.username ?? '',
      password: '',
      databaseName: datasource.database_name ?? '',
      rawUrl: '',
      activate: true,
    });
    setDialog({ mode: 'edit', datasource });
  };

  const closeDialog = () => {
    if (modalPending) return;
    setDialog(null);
    setServerError(null);
    setModalTestResult(null);
    setModalTestError(null);
  };

  const applyServerError = (error: unknown, fallback: string) => {
    if (error instanceof OpsApiError) {
      const field = typeof error.details?.field === 'string' ? error.details.field : null;
      const map: Record<string, FormField> = {
        name: 'name',
        host: 'host',
        port: 'port',
        database_name: 'databaseName',
        raw_url: 'rawUrl',
      };
      if (field && map[field]) {
        setFieldErrors((previous) => ({ ...previous, [map[field]]: error.message }));
        return;
      }
      setServerError(errorText(error) || fallback);
      return;
    }
    setServerError(error instanceof Error ? error.message : fallback);
  };

  const updateField = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
    setModalTestResult(null);
    setModalTestError(null);
  };

  const runModalTest = () => {
    const built = buildTestPayload(formMode, form, dialog?.mode === 'edit' ? dialog.datasource : null);
    setModalTestError(null);
    setModalTestResult(null);
    if (!built.ok) {
      setModalTestError(built.message);
      return;
    }
    modalTestMutation.mutate(built.payload, {
      onSuccess: (result) => {
        setModalTestResult(result);
        if (result.ok) {
          toast({
            title: copy.testDone,
            description: `${dialectLabel(result.dialect)} · ${result.schema_ready ? copy.schemaReady : copy.schemaMissing(result.missing_tables.length)} · ${copy.duration} ${formatInteger(result.duration_ms)}ms`,
            variant: result.schema_ready ? 'success' : 'warning',
          });
        }
      },
      onError: (error) => setModalTestError(errorText(error)),
    });
  };

  const save = () => {
    if (!dialog) return;
    const editing = dialog.mode === 'edit' ? dialog.datasource : null;
    const errors = validateForm(formMode, form, editing);
    setFieldErrors(errors);
    setServerError(null);
    if (Object.keys(errors).length > 0) return;

    if (editing) {
      updateMutation.mutate(
        { id: editing.id, body: updatePayload(form, formMode, editing) },
        {
          onSuccess: (response) => {
            setDialog(null);
            toast(reloadToast(response.reload, response.item.name, copy.updated));
          },
          onError: (error) => applyServerError(error, copy.updateFailed),
        },
      );
    } else {
      createMutation.mutate(createPayload(form, formMode), {
        onSuccess: (response) => {
          setDialog(null);
          toast(reloadToast(response.reload, response.item.name, copy.created));
        },
        onError: (error) => applyServerError(error, copy.createFailed),
      });
    }
  };

  /* -- row actions ------------------------------------------------- */

  const runTest = (datasourceId: number, name: string) => {
    testMutation.mutate(
      { datasource_id: datasourceId },
      {
        onSuccess: (result) => {
          setDiagnostics((previous) => ({ ...previous, [datasourceId]: result }));
          toast({
            title: result.ok ? copy.testDone : copy.testFailed,
            description: result.ok
              ? `${name} · ${dialectLabel(result.dialect)} · ${result.schema_ready ? copy.schemaReady : copy.schemaMissing(result.missing_tables.length)} · ${copy.duration} ${formatInteger(result.duration_ms)}ms`
              : `${name} · ${result.error ?? result.message}`,
            variant: result.ok ? (result.schema_ready ? 'success' : 'warning') : 'error',
          });
        },
        onError: (error) => {
          toast({ title: copy.testFailed, description: `${name} · ${errorText(error)}`, variant: 'error' });
        },
      },
    );
  };

  const activate = (datasource: DatasourcePublic) => {
    activateMutation.mutate(datasource.id, {
      onSuccess: (response) => {
        toast(reloadToast(response.reload, datasource.name, copy.activateDone));
      },
      onError: (error) => {
        toast({
          title: copy.activateFailed,
          description: errorText(error),
          variant: 'error',
        });
      },
    });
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
        toast({ title: copy.deleted, description: deleting.name, variant: 'success' });
        setDeleting(null);
      },
      onError: (error) => setDeleteError(errorText(error)),
    });
  };

  /* -- render ------------------------------------------------------ */

  const activeTesting =
    testMutation.isPending && testMutation.variables?.datasource_id === activeStatus?.active_id;

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.datasources.title}</h1>
          <p className="page-desc">{zh.pages.datasources.description}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            loading={datasourcesQuery.isFetching}
            leadingIcon={<RefreshCw size={12} strokeWidth={1.9} />}
            onClick={() => void datasourcesQuery.refetch()}
          >
            {copy.refresh}
          </Button>
          {canAdmin && (
            <Button
              variant="primary"
              leadingIcon={<Plus size={13} strokeWidth={2} />}
              disabled={!mutationsEnabled}
              title={blockedReason}
              onClick={openCreate}
            >
              {copy.add}
            </Button>
          )}
        </div>
      </div>

      {datasourcesQuery.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-[124px] w-full" />
          <Skeleton className="h-[104px] w-full" />
          <Skeleton className="h-[104px] w-full" />
        </div>
      ) : datasourcesQuery.isError ? (
        <Card>
          <EmptyState
            icon={<AlertTriangle size={16} strokeWidth={1.7} />}
            title={copy.loadFailed}
            description={errorText(datasourcesQuery.error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => void datasourcesQuery.refetch()}>
                {copy.retry}
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="space-y-5">
          {/* Active datasource -------------------------------------- */}
          <Card className="relative overflow-hidden">
            <span
              aria-hidden="true"
              className="absolute inset-x-0 top-0 h-[2px]"
              style={{ backgroundColor: activeMeta.color }}
            />
            <div className="flex flex-wrap items-start justify-between gap-4 px-4 pb-4 pt-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="eyebrow">{copy.activeEyebrow}</span>
                  <Badge tone={activeMeta.tone} size="sm" dot>
                    {activeMeta.label}
                  </Badge>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-2">
                  <h2 className="text-[16px] font-semibold tracking-[-0.01em] text-ink">
                    {activeStatus?.active_name ?? copy.unconfiguredTitle}
                  </h2>
                  {activeStatus?.configured && (
                    <Badge tone="neutral" size="sm" mono>
                      {dialectLabel(activeStatus.dialect)}
                    </Badge>
                  )}
                </div>
                <div
                  className="mono mt-1.5 max-w-[80ch] truncate text-[10.5px] text-faint"
                  title={activeDatasource?.masked_url ?? undefined}
                >
                  {activeDatasource?.masked_url ?? (activeStatus?.configured ? copy.rawMode : copy.notConfiguredHint)}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-faint">
                  {activeStatus?.active_id != null && (
                    <span className="mono">
                      {copy.activeId} #{activeStatus.active_id}
                    </span>
                  )}
                  {activeStatus?.configured ? (
                    <span>{activeStatus.available ? copy.connected : copy.disconnected}</span>
                  ) : (
                    <span>{copy.notConfiguredHint}</span>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {activeStatus?.active_id != null && (
                  <Button
                    variant="secondary"
                    size="sm"
                    loading={activeTesting}
                    disabled={!canTest || (testMutation.isPending && !activeTesting)}
                    title={testBlockedReason}
                    leadingIcon={activeTesting ? undefined : <PlugZap size={11} strokeWidth={1.9} />}
                    onClick={() =>
                      runTest(
                        activeStatus.active_id as number,
                        activeDatasource?.name ?? activeStatus.active_name ?? copy.unknown,
                      )
                    }
                  >
                    {activeTesting ? copy.retesting : copy.retest}
                  </Button>
                )}
                {!activeStatus?.configured && canAdmin && (
                  <Button
                    variant="primary"
                    size="sm"
                    leadingIcon={<Plus size={12} strokeWidth={2} />}
                    disabled={!mutationsEnabled}
                    title={blockedReason}
                    onClick={openCreate}
                  >
                    {copy.add}
                  </Button>
                )}
              </div>
            </div>

            {activeStatus?.configured && activeStatus.error && (
              <div className="flex items-start gap-2 border-t border-[color-mix(in_srgb,var(--warn)_24%,transparent)] bg-warn-soft px-4 py-2 text-[10.5px] leading-relaxed text-warn-ink">
                <ShieldAlert size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                <span className="min-w-0 break-words">{activeStatus.error}</span>
              </div>
            )}

            {activeStatus?.active_id != null && diagnostics[activeStatus.active_id] && (
              <div className="border-t border-line p-3">
                <DatasourceDiagnostic result={diagnostics[activeStatus.active_id]} />
              </div>
            )}
          </Card>

          {/* Saved profiles ---------------------------------------- */}
          <section aria-label={copy.profilesTitle}>
            <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
              <div>
                <div className="eyebrow">{copy.profilesEyebrow}</div>
                <h2 className="mt-0.5 text-[14px] font-semibold tracking-[-0.01em] text-ink">
                  {copy.profilesTitle}
                </h2>
                <p className="mt-1 max-w-[72ch] text-[11px] leading-relaxed text-muted">
                  {copy.profilesDesc}
                </p>
              </div>
              <Badge tone="neutral" size="sm">
                {formatInteger(items.length)}
              </Badge>
            </div>

            {items.length === 0 ? (
              <Card>
                <EmptyState
                  icon={<DatabaseZap size={16} strokeWidth={1.7} />}
                  title={copy.emptyTitle}
                  description={copy.emptyHint}
                  action={
                    canAdmin ? (
                      <Button
                        variant="primary"
                        size="sm"
                        leadingIcon={<Plus size={12} strokeWidth={2} />}
                        disabled={!mutationsEnabled}
                        title={blockedReason}
                        onClick={openCreate}
                      >
                        {copy.addFirst}
                      </Button>
                    ) : undefined
                  }
                />
              </Card>
            ) : (
              <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
                {items.map((datasource) => {
                  const isActive = datasource.is_active;
                  const isTesting =
                    testMutation.isPending &&
                    testMutation.variables?.datasource_id === datasource.id;
                  const isActivating =
                    activateMutation.isPending && activateMutation.variables === datasource.id;
                  const testMeta = lastTestMeta(datasource);
                  const dot = cardDotColor(datasource, activeStatus);

                  return (
                    <Card key={datasource.id} className="overflow-hidden">
                      <div className="flex flex-wrap items-start gap-3 px-4 pb-3 pt-4">
                        <span
                          aria-hidden="true"
                          className="mt-1 size-[7px] shrink-0 rounded-full"
                          style={{
                            backgroundColor: dot,
                            boxShadow: `0 0 0 3px color-mix(in srgb, ${dot} 16%, transparent)`,
                          }}
                        />

                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <h3 className="text-[13px] font-semibold tracking-[-0.005em] text-ink">
                              {datasource.name}
                            </h3>
                            {isActive && (
                              <Badge tone="accent" size="sm" dot>
                                {copy.current}
                              </Badge>
                            )}
                            <Badge tone="neutral" size="sm" mono>
                              {datasource.db_type}
                            </Badge>
                          </div>
                          <div
                            className="mono mt-1 truncate text-[10px] text-faint"
                            title={datasource.masked_url ?? undefined}
                          >
                            {datasource.masked_url ?? '—'}
                          </div>
                          <div className="mt-0.5 truncate text-[10px] text-muted" title={endpointLabel(datasource)}>
                            {endpointLabel(datasource)}
                          </div>
                          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[9.5px] text-faint">
                            <Badge tone={testMeta.tone} size="sm">
                              {testMeta.label}
                            </Badge>
                            <span className="tnum">
                              {copy.lastTested}{' '}
                              {datasource.last_tested_at
                                ? formatDateTime(datasource.last_tested_at, { includeZone: true })
                                : copy.neverTested}
                            </span>
                            {datasource.is_active && (
                              <span className="tnum">
                                {activeStatus?.available ? copy.connected : copy.disconnected}
                              </span>
                            )}
                          </div>
                        </div>

                        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                          <Button
                            variant={isActive ? 'ghost' : 'secondary'}
                            size="sm"
                            loading={isActivating}
                            disabled={!canMutate || isActive || (activateMutation.isPending && !isActivating)}
                            title={isActive ? copy.current : blockedReason}
                            leadingIcon={
                              isActivating ? undefined : <Zap size={11} strokeWidth={1.9} />
                            }
                            onClick={() => activate(datasource)}
                          >
                            {isActive ? copy.current : isActivating ? copy.activating : copy.activate}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            loading={isTesting}
                            disabled={!canTest || (testMutation.isPending && !isTesting)}
                            title={testBlockedReason}
                            leadingIcon={isTesting ? undefined : <PlugZap size={11} strokeWidth={1.9} />}
                            onClick={() => runTest(datasource.id, datasource.name)}
                          >
                            {isTesting ? copy.testing : copy.test}
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={copy.edit}
                            title={canMutate ? copy.edit : blockedReason}
                            disabled={!canMutate || isActivating}
                            onClick={() => openEdit(datasource)}
                          >
                            <Pencil size={12} strokeWidth={1.9} />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={copy.delete}
                            title={canMutate ? copy.delete : blockedReason}
                            disabled={!canMutate || isActivating}
                            onClick={() => {
                              setDeleteError(null);
                              setDeleting(datasource);
                            }}
                          >
                            <Trash2 size={12} strokeWidth={1.9} />
                          </Button>
                        </div>
                      </div>

                      {datasource.last_status === 'error' && datasource.last_error && (
                        <div className="flex items-start gap-2 border-t border-[color-mix(in_srgb,var(--danger)_22%,transparent)] bg-danger-soft px-4 py-1.5 text-[10px] leading-relaxed text-danger-ink">
                          <ShieldAlert size={10} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                          <span className="mono min-w-0 break-words">{datasource.last_error}</span>
                        </div>
                      )}

                      {diagnostics[datasource.id] && (
                        <div className="border-t border-line p-3">
                          <DatasourceDiagnostic result={diagnostics[datasource.id]} />
                        </div>
                      )}
                    </Card>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}

      {/* Add / edit dialog ---------------------------------------- */}
      <Dialog
        open={dialog !== null}
        onOpenChange={(open) => {
          if (!open) closeDialog();
        }}
        labelledBy={titleId}
        closeOnScrim={!modalPending}
        closeOnEscape={!modalPending}
        className="max-w-[640px]"
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div>
            <div className="eyebrow">
              {dialog?.mode === 'edit' ? copy.editEyebrow : copy.createEyebrow}
            </div>
            <h2 id={titleId} className="mt-1 text-[14px] font-semibold text-ink">
              {dialog?.mode === 'edit' ? copy.editTitle : copy.createTitle}
            </h2>
          </div>
          <Button variant="ghost" size="icon" onClick={closeDialog} aria-label={copy.cancel}>
            <span aria-hidden="true">×</span>
          </Button>
        </div>

        <div className="min-h-0 flex-1 space-y-3.5 overflow-y-auto px-5 py-4">
          <Input
            label={copy.formName}
            value={form.name}
            onChange={(event) => updateField('name', event.target.value)}
            placeholder={copy.formNamePlaceholder}
            error={fieldErrors.name}
            autoComplete="off"
            maxLength={255}
          />

          <div className="flex items-center gap-1 rounded-[4px] border border-line bg-panel2 p-0.5">
            {(
              [
                { value: 'structured', label: copy.tabStructured, icon: Database },
                { value: 'dsn', label: copy.tabDsn, icon: Link2 },
              ] as const
            ).map((tab) => {
              const Icon = tab.icon;
              const selected = formMode === tab.value;
              return (
                <button
                  key={tab.value}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => {
                    setFormMode(tab.value);
                    setFieldErrors({});
                    setModalTestResult(null);
                    setModalTestError(null);
                  }}
                  className={cn(
                    'inline-flex h-7 flex-1 items-center justify-center gap-1.5 rounded-[3px] px-2 text-[11px] transition-colors duration-[140ms]',
                    selected
                      ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
                      : 'text-faint hover:text-muted',
                  )}
                >
                  <Icon size={11} strokeWidth={1.9} />
                  {tab.label}
                  {tab.value === 'structured' && (
                    <span className="mono rounded-[2px] bg-accent-soft px-1 py-0.5 text-[8.5px] font-medium tracking-[0.04em] text-accent-ink">
                      {copy.recommended}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          {formMode === 'structured' ? (
            <>
              <div className="flex items-center justify-between gap-3 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_40%,transparent)] px-3 py-2">
                <div className="min-w-0">
                  <div className="text-[11.5px] text-ink">{copy.dbType}</div>
                  <div className="mt-0.5 text-[10px] text-faint">{copy.dbTypeHint}</div>
                </div>
                <div className="inline-flex shrink-0 rounded-[3px] border border-line bg-panel p-0.5">
                  {(['mysql', 'sqlite'] as const).map((type) => (
                    <button
                      key={type}
                      type="button"
                      aria-pressed={form.dbType === type}
                      onClick={() => updateField('dbType', type)}
                      className={cn(
                        'inline-flex h-5 items-center rounded-[2px] px-2 text-[10px] transition-colors duration-[140ms]',
                        form.dbType === type
                          ? 'bg-accent-soft text-accent-ink'
                          : 'text-faint hover:text-muted',
                      )}
                    >
                      {type === 'mysql' ? copy.mysql : copy.sqlite}
                    </button>
                  ))}
                </div>
              </div>

              {form.dbType === 'mysql' ? (
                <>
                  <div className="grid grid-cols-[minmax(0,1fr)_112px] gap-2">
                    <Input
                      label={copy.host}
                      value={form.host}
                      onChange={(event) => updateField('host', event.target.value)}
                      placeholder={copy.hostPlaceholder}
                      error={fieldErrors.host}
                      mono
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <Input
                      label={copy.port}
                      value={form.port}
                      onChange={(event) => updateField('port', event.target.value)}
                      placeholder={copy.portPlaceholder}
                      error={fieldErrors.port}
                      inputMode="numeric"
                      mono
                      autoComplete="off"
                    />
                  </div>

                  <div className="grid gap-2 sm:grid-cols-2">
                    <Input
                      label={copy.username}
                      value={form.username}
                      onChange={(event) => updateField('username', event.target.value)}
                      placeholder={copy.usernamePlaceholder}
                      mono
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <Input
                      label={copy.password}
                      type={showPassword ? 'text' : 'password'}
                      value={form.password}
                      onChange={(event) => updateField('password', event.target.value)}
                      placeholder={
                        dialog?.mode === 'edit' && dialog.datasource.has_password
                          ? copy.passwordKeepPlaceholder
                          : copy.passwordPlaceholder
                      }
                      hint={
                        dialog?.mode === 'edit' && dialog.datasource.has_password
                          ? copy.passwordKeepHint
                          : copy.passwordHint
                      }
                      autoComplete="new-password"
                      trailing={
                        <button
                          type="button"
                          onClick={() => setShowPassword((previous) => !previous)}
                          aria-label={showPassword ? zh.auth.hidePassword : zh.auth.showPassword}
                          title={showPassword ? zh.auth.hidePassword : zh.auth.showPassword}
                          className="mr-1 inline-flex size-6 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
                        >
                          {showPassword ? (
                            <EyeOff size={13} strokeWidth={1.8} />
                          ) : (
                            <Eye size={13} strokeWidth={1.8} />
                          )}
                        </button>
                      }
                    />
                  </div>

                  <Input
                    label={copy.databaseName}
                    value={form.databaseName}
                    onChange={(event) => updateField('databaseName', event.target.value)}
                    placeholder={copy.databaseNamePlaceholder}
                    error={fieldErrors.databaseName}
                    mono
                    autoComplete="off"
                    spellCheck={false}
                  />
                </>
              ) : (
                <Input
                  label={copy.sqlitePath}
                  value={form.databaseName}
                  onChange={(event) => updateField('databaseName', event.target.value)}
                  placeholder={copy.sqlitePathPlaceholder}
                  error={fieldErrors.databaseName}
                  hint={copy.sqlitePathHint}
                  mono
                  autoComplete="off"
                  spellCheck={false}
                />
              )}
            </>
          ) : (
            <Input
              label={copy.rawUrl}
              value={form.rawUrl}
              onChange={(event) => updateField('rawUrl', event.target.value)}
              placeholder={
                dialog?.mode === 'edit' && dialog.datasource.uses_raw_url
                  ? copy.rawUrlKeepPlaceholder
                  : copy.rawUrlPlaceholder
              }
              error={fieldErrors.rawUrl}
              hint={copy.rawUrlHint}
              mono
              autoComplete="off"
              spellCheck={false}
            />
          )}

          {dialog?.mode === 'edit' && (
            <div className="flex items-start gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_42%,transparent)] px-3 py-2 text-[10px] leading-relaxed text-faint">
              <Info size={11} strokeWidth={1.8} className="mt-0.5 shrink-0" />
              <span>
                {formMode === 'dsn'
                  ? copy.editDsnNote
                  : dialog.datasource.uses_raw_url && dialog.datasource.has_password
                    ? copy.editPasswordNote
                    : copy.editActivateNote}
              </span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_32%,transparent)] px-3 py-2">
            <Button
              size="sm"
              variant="secondary"
              loading={modalTestMutation.isPending}
              disabled={!canTest}
              title={testBlockedReason}
              leadingIcon={
                modalTestMutation.isPending ? undefined : <PlugZap size={11} strokeWidth={1.9} />
              }
              onClick={runModalTest}
            >
              {modalTestMutation.isPending ? copy.testing : copy.test}
            </Button>
            <span className="text-[10px] text-faint">{copy.testBeforeSave}</span>
          </div>

          {modalTestError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[10.5px] leading-relaxed text-danger-ink"
            >
              {modalTestError}
            </div>
          )}

          {modalTestResult && <DatasourceDiagnostic result={modalTestResult} />}

          {dialog?.mode !== 'edit' && (
            <label className="flex items-start justify-between gap-3 rounded-[4px] border border-line px-3 py-2">
              <span className="flex min-w-0 items-start gap-2">
                <Zap size={12} strokeWidth={1.9} className="mt-0.5 shrink-0 text-accent-ink" />
                <span className="min-w-0">
                  <span className="block text-[11.5px] text-ink">{copy.activateLabel}</span>
                  <span className="mt-0.5 block text-[10px] leading-relaxed text-faint">
                    {copy.activateHint}
                  </span>
                </span>
              </span>
              <input
                type="checkbox"
                checked={form.activate}
                onChange={(event) => updateField('activate', event.target.checked)}
                className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]"
              />
            </label>
          )}

          {serverError && (
            <div
              role="alert"
              className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2 text-[11px] leading-relaxed text-danger-ink"
            >
              {serverError}
            </div>
          )}

          {!canMutate && (
            <div className="text-[10px] text-faint">{blockedReason}</div>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
          <Button variant="ghost" onClick={closeDialog} disabled={modalPending}>
            {copy.cancel}
          </Button>
          <Button
            variant="primary"
            loading={modalPending}
            disabled={!canMutate}
            title={blockedReason}
            onClick={save}
          >
            {modalPending ? copy.saving : copy.save}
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
                { label: 'ID', value: String(deleting.id), mono: true },
                { label: copy.dbType, value: deleting.db_type, mono: true },
                {
                  label: zh.common.status,
                  value: deleting.is_active ? copy.current : copy.inactive,
                  tone: deleting.is_active ? 'warn' : 'default',
                },
                {
                  label: copy.maskedUrl,
                  value: deleting.masked_url ?? '—',
                  mono: true,
                },
              ]
            : []
        }
        consequences={[
          copy.deleteConsequence1,
          copy.deleteConsequence2,
          copy.deleteConsequence3,
          ...(deleting?.is_active ? [copy.activeDeleteNote] : []),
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
