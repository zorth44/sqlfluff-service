import { useMemo, useState } from 'react';
import { z } from 'zod';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Download,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { AuditEntry, AuditQuery, AuditResult } from '@/api/types';
import {
  downloadAuditCsv,
  saveDownload,
  useAudit,
  useVerifyAudit,
} from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useUrlFilters } from '@/lib/urlState';
import { useDebouncedValue } from '@/lib/hooks';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';
import { formatDurationMs, formatInteger } from '@/lib/format';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { SkeletonRows } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { FilterBar } from '@/components/data/FilterBar';
import { Pagination } from '@/components/data/Pagination';
import { MaskedField } from '@/components/data/MaskedField';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';

const copy = {
  eyebrow: 'TRUST · ADMIN',
  title: '审计日志',
  description: '追加写入、SHA-256 哈希链保护的运维操作记录；任何修改都会破坏链完整性。',
  verify: '校验哈希链完整性',
  verifying: '校验中…',
  verified: 'SHA-256 哈希链完整',
  broken: 'SHA-256 哈希链断裂',
  notVerified: '尚未校验',
  verifyHint: '从创世哈希开始逐条重算 prev_hash + entry_hash。',
  checked: (count: number) => `已校验 ${formatInteger(count)} 条`,
  brokenAt: (id: number) => `断点 #${formatInteger(id)}`,
  exportCsv: '导出 CSV',
  exportStarted: '审计导出已开始',
  exportFailed: '审计导出失败',
  actor: '操作者 ID',
  action: '动作',
  actionPlaceholder: '如 job.cancel',
  targetType: '目标类型',
  result: '结果',
  all: '全部',
  from: '开始日期',
  to: '结束日期',
  reset: '清除筛选',
  time: '时间',
  actorCol: '操作者',
  actionCol: '动作',
  target: '目标',
  resultCol: '结果',
  duration: '耗时',
  hash: '链哈希',
  id: 'ID',
  expand: '展开明细',
  collapse: '收起明细',
  noEntries: '没有匹配的审计记录',
  noEntriesHint: '调整筛选条件或日期范围后重试。',
  loadFailed: '审计日志加载失败',
  retry: '重试',
  appendOnly: 'APPEND-ONLY',
  params: 'params_json',
  beforeState: 'before_state_json',
  resultDetail: 'result_detail_json',
  chain: '哈希链',
  requestMeta: '请求元数据',
  serviceRequestId: 'service_request_id',
  requestId: 'request_id',
  prevHash: 'prev_hash',
  entryHash: 'entry_hash',
  ip: 'IP',
  authMode: '认证模式',
  role: '角色',
  targetIds: '目标 ID',
  noValue: '—',
  note: '审计条目只追加、不修改；哈希链断点通常意味着数据库被外部篡改。',
  filtersActorHint: '输入数字 actor_id',
  actorInvalid: '请输入正整数 actor_id',
};

const auditSchema = z.object({
  actor: z.string().default(''),
  action: z.string().default(''),
  target_type: z.string().default(''),
  result: z.enum(['', 'success', 'partial', 'failure', 'blocked', 'error']).default(''),
  created_from: z.string().default(''),
  created_to: z.string().default(''),
  page: z.coerce.number().int().min(1).default(1),
  page_size: z.coerce.number().int().min(10).max(100).default(50),
});

const RESULT_OPTIONS = [
  { value: '', label: copy.all },
  { value: 'success', label: zh.auditResult.success },
  { value: 'partial', label: zh.auditResult.partial },
  { value: 'failure', label: zh.auditResult.failure },
  { value: 'blocked', label: zh.auditResult.blocked },
  { value: 'error', label: zh.auditResult.error },
];

const TARGET_OPTIONS = [
  { value: '', label: copy.all },
  { value: 'job', label: 'job' },
  { value: 'task', label: 'task' },
  { value: 'instance', label: 'instance' },
  { value: 'settings', label: 'settings' },
  { value: 'user', label: 'user' },
  { value: 'system', label: 'system' },
  { value: 'session', label: 'session' },
  { value: 'view', label: 'view' },
  { value: 'playground', label: 'playground' },
];

const RESULT_TONE: Record<AuditResult, BadgeTone> = {
  success: 'ok',
  partial: 'warn',
  failure: 'danger',
  blocked: 'warn',
  error: 'danger',
};

const ROLE_LABEL: Record<string, string> = {
  viewer: zh.auth.roles.viewer,
  operator: zh.auth.roles.operator,
  admin: zh.auth.roles.admin,
};

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function safeJson(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function shortHash(hash: string | null | undefined): string {
  if (!hash) return '—';
  return hash.length > 14 ? `${hash.slice(0, 10)}…${hash.slice(-4)}` : hash;
}

function AuditDetail({ entry }: { entry: AuditEntry }) {
  const params = safeJson(entry.params);
  const before = safeJson(entry.before_state);
  const detail = safeJson(entry.result_detail);

  return (
    <div className="space-y-3 bg-[color-mix(in_srgb,var(--panel-2)_32%,transparent)] px-4 py-3">
      <div className="grid gap-x-6 gap-y-1 sm:grid-cols-2 xl:grid-cols-3">
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.serviceRequestId}</span>
          <span className="mono min-w-0 truncate text-[10px] text-muted" title={entry.service_request_id ?? undefined}>
            {entry.service_request_id ?? copy.noValue}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.requestId}</span>
          <span className="mono min-w-0 truncate text-[10px] text-muted" title={entry.request_id}>
            {entry.request_id}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.ip}</span>
          <span className="mono text-[10px] text-muted">{entry.ip ?? copy.noValue}</span>
        </div>
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.authMode}</span>
          <span className="mono text-[10px] text-muted">{entry.auth_mode}</span>
        </div>
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.targetIds}</span>
          <span className="mono min-w-0 truncate text-[10px] text-muted" title={entry.target_ids.join(', ')}>
            {entry.target_ids.length > 0 ? entry.target_ids.join(', ') : copy.noValue}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3 border-b border-line py-1">
          <span className="text-[10px] text-faint">{copy.duration}</span>
          <span className="mono tnum text-[10px] text-muted">{formatDurationMs(entry.duration_ms)}</span>
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <MaskedField label={copy.params} value={params} multiline compact copyable={Boolean(params)} />
        <MaskedField
          label={copy.beforeState}
          value={before}
          multiline
          compact
          copyable={Boolean(before)}
        />
        <MaskedField
          label={copy.resultDetail}
          value={detail}
          multiline
          compact
          copyable={Boolean(detail)}
        />
      </div>

      <div>
        <div className="eyebrow mb-1.5">{copy.chain}</div>
        <div className="grid gap-2 lg:grid-cols-2">
          <MaskedField label={copy.prevHash} value={entry.prev_hash} compact />
          <MaskedField label={copy.entryHash} value={entry.entry_hash} compact />
        </div>
      </div>
    </div>
  );
}

export default function AuditPage() {
  const { value: filters, setValue: setFilters, reset, isDefault } = useUrlFilters(auditSchema);
  const { toast } = useToast();
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [verifyRequested, setVerifyRequested] = useState(false);
  const [exporting, setExporting] = useState(false);
  const debouncedAction = useDebouncedValue(filters.action, 220);

  const actorId = useMemo(() => {
    const parsed = Number(filters.actor);
    return filters.actor.trim() !== '' && Number.isInteger(parsed) && parsed > 0
      ? parsed
      : undefined;
  }, [filters.actor]);
  const actorInvalid = filters.actor.trim() !== '' && actorId === undefined;
  const createdFrom = filters.created_from
    ? `${filters.created_from}T00:00:00.000000Z`
    : undefined;
  const createdTo = filters.created_to
    ? `${filters.created_to}T23:59:59.999999Z`
    : undefined;

  const params: AuditQuery = useMemo(
    () => ({
      actor_id: actorId,
      action: debouncedAction.trim() || undefined,
      target_type: filters.target_type || undefined,
      result: filters.result || undefined,
      created_from: createdFrom,
      created_to: createdTo,
      page: filters.page,
      page_size: filters.page_size,
    }),
    [
      actorId,
      debouncedAction,
      filters.target_type,
      filters.result,
      createdFrom,
      createdTo,
      filters.page,
      filters.page_size,
    ],
  );

  const audit = useAudit(params);
  const verify = useVerifyAudit(verifyRequested);

  const chips = useMemo(() => {
    const list: Array<{ key: string; label: string; value?: string; onRemove?: () => void }> = [];
    if (filters.actor.trim()) {
      list.push({
        key: 'actor',
        label: copy.actor,
        value: filters.actor,
        onRemove: () => setFilters({ actor: '' }),
      });
    }
    if (filters.action.trim()) {
      list.push({
        key: 'action',
        label: copy.action,
        value: filters.action,
        onRemove: () => setFilters({ action: '' }),
      });
    }
    if (filters.target_type) {
      list.push({
        key: 'target_type',
        label: copy.targetType,
        value: filters.target_type,
        onRemove: () => setFilters({ target_type: '' }),
      });
    }
    if (filters.result) {
      list.push({
        key: 'result',
        label: copy.result,
        value: zh.auditResult[filters.result],
        onRemove: () => setFilters({ result: '' }),
      });
    }
    if (filters.created_from) {
      list.push({
        key: 'created_from',
        label: copy.from,
        value: filters.created_from,
        onRemove: () => setFilters({ created_from: '' }),
      });
    }
    if (filters.created_to) {
      list.push({
        key: 'created_to',
        label: copy.to,
        value: filters.created_to,
        onRemove: () => setFilters({ created_to: '' }),
      });
    }
    return list;
  }, [filters, setFilters]);

  const handleVerify = () => {
    setVerifyRequested(true);
    if (verifyRequested) void verify.refetch();
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const result = await downloadAuditCsv({
        actor_id: actorId,
        action: filters.action.trim() || undefined,
        target_type: filters.target_type || undefined,
        result: filters.result || undefined,
        created_from: createdFrom,
        created_to: createdTo,
      });
      saveDownload(result, 'audit-log.csv');
      toast({ title: copy.exportStarted, description: copy.note, variant: 'success' });
    } catch (error) {
      toast({ title: copy.exportFailed, description: errorText(error), variant: 'error' });
    } finally {
      setExporting(false);
    }
  };

  const rows = audit.data?.items ?? [];
  const verifyResult = verify.data;
  const verifyTone = verifyResult ? (verifyResult.ok ? 'ok' : 'danger') : 'muted';

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{copy.title}</h1>
          <p className="page-desc">{copy.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Badge tone="accent" mono>
            {copy.appendOnly}
          </Badge>
          <FreshnessBadge freshness={audit.data?.freshness} tier="T1" />
          <Button
            variant="secondary"
            loading={exporting}
            leadingIcon={<Download size={13} strokeWidth={1.9} />}
            onClick={() => void handleExport()}
          >
            {copy.exportCsv}
          </Button>
        </div>
      </div>

      <Card className="mb-4 overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <span
            className={cn(
              'flex size-9 shrink-0 items-center justify-center rounded-[5px] border',
              verifyTone === 'ok'
                ? 'border-[color-mix(in_srgb,var(--ok)_32%,transparent)] bg-ok-soft text-ok-ink'
                : verifyTone === 'danger'
                  ? 'border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft text-danger-ink'
                  : 'border-line bg-panel2 text-muted',
            )}
          >
            {verifyTone === 'danger' ? (
              <ShieldAlert size={17} strokeWidth={1.8} />
            ) : (
              <ShieldCheck size={17} strokeWidth={1.8} />
            )}
          </span>
          <div className="min-w-0 flex-1">
            <div className="eyebrow">SHA-256 HASH CHAIN</div>
            <div className="mt-1 text-[12.5px] font-medium text-ink">{copy.verifyHint}</div>
            <div className="mt-0.5 text-[10px] text-faint">{copy.note}</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {verifyRequested && verify.isFetching ? (
              <Badge tone="accent" dot>
                {copy.verifying}
              </Badge>
            ) : verifyResult ? (
              <>
                <Badge tone={verifyTone === 'ok' ? 'ok' : 'danger'} dot>
                  {verifyResult.ok ? copy.verified : copy.broken}
                </Badge>
                <span className="tnum text-[11px] text-muted">
                  {copy.checked(verifyResult.checked)}
                  {typeof verifyResult.broken_at === 'number' &&
                    ` · ${copy.brokenAt(verifyResult.broken_at)}`}
                </span>
              </>
            ) : (
              <Badge tone="muted" dot>
                {copy.notVerified}
              </Badge>
            )}
            <Button
              variant="primary"
              loading={verify.isFetching}
              leadingIcon={<ShieldCheck size={13} strokeWidth={1.9} />}
              onClick={handleVerify}
            >
              {copy.verify}
            </Button>
          </div>
        </div>
        {verifyResult && (
          <div
            className={cn(
              'border-t px-4 py-2 text-[10.5px] leading-relaxed',
              verifyResult.ok
                ? 'border-[color-mix(in_srgb,var(--ok)_24%,transparent)] bg-ok-soft text-ok-ink'
                : 'border-[color-mix(in_srgb,var(--danger)_24%,transparent)] bg-danger-soft text-danger-ink',
            )}
          >
            {verifyResult.message}
          </div>
        )}
        {verify.isError && (
          <div className="flex items-start gap-2 border-t border-[color-mix(in_srgb,var(--danger)_24%,transparent)] bg-danger-soft px-4 py-2 text-[10.5px] text-danger-ink">
            <AlertTriangle size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
            {errorText(verify.error)}
          </div>
        )}
      </Card>

      <FilterBar chips={chips} onClearAll={chips.length > 0 ? () => reset() : undefined}>
        <Input
          value={filters.actor}
          onChange={(event) => setFilters({ actor: event.target.value })}
          placeholder={copy.actor}
          title={copy.filtersActorHint}
          aria-label={copy.actor}
          inputMode="numeric"
          error={actorInvalid ? copy.actorInvalid : undefined}
          containerClassName="w-[108px]"
          mono
        />
        <Input
          value={filters.action}
          onChange={(event) => setFilters({ action: event.target.value })}
          placeholder={copy.actionPlaceholder}
          aria-label={copy.action}
          containerClassName="w-[156px]"
          mono
        />
        <Select
          value={filters.target_type}
          onChange={(event) => setFilters({ target_type: event.target.value })}
          options={TARGET_OPTIONS}
          aria-label={copy.targetType}
          containerClassName="w-[132px]"
        />
        <Select
          value={filters.result}
          onChange={(event) =>
            setFilters({ result: event.target.value as typeof filters.result })
          }
          options={RESULT_OPTIONS}
          aria-label={copy.result}
          containerClassName="w-[122px]"
        />
        <Input
          type="date"
          value={filters.created_from}
          onChange={(event) => setFilters({ created_from: event.target.value })}
          aria-label={copy.from}
          title={copy.from}
          containerClassName="w-[142px]"
          mono
        />
        <Input
          type="date"
          value={filters.created_to}
          onChange={(event) => setFilters({ created_to: event.target.value })}
          aria-label={copy.to}
          title={copy.to}
          containerClassName="w-[142px]"
          mono
        />
        {!isDefault && (
          <Button variant="ghost" size="sm" onClick={() => reset()}>
            {copy.reset}
          </Button>
        )}
      </FilterBar>

      <Card className="mt-4 overflow-hidden">
        <div className="overflow-x-auto">
          {audit.isPending ? (
            <div className="p-4">
              <SkeletonRows rows={8} />
            </div>
          ) : audit.isError ? (
            <EmptyState
              icon={<AlertTriangle size={15} strokeWidth={1.7} />}
              title={copy.loadFailed}
              description={errorText(audit.error)}
              action={
                <Button variant="secondary" size="sm" onClick={() => void audit.refetch()}>
                  {copy.retry}
                </Button>
              }
            />
          ) : rows.length === 0 ? (
            <EmptyState
              compact
              icon={<ShieldCheck size={15} strokeWidth={1.7} />}
              title={copy.noEntries}
              description={copy.noEntriesHint}
            />
          ) : (
            <table className="data-table">
              <thead>
                <tr>
                  <th className="w-8" aria-label={copy.expand} />
                  <th className="text-right">{copy.id}</th>
                  <th>{copy.time}</th>
                  <th>{copy.actorCol}</th>
                  <th>{copy.actionCol}</th>
                  <th>{copy.target}</th>
                  <th>{copy.resultCol}</th>
                  <th className="text-right">{copy.duration}</th>
                  <th>{copy.hash}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((entry) => {
                  const expanded = expandedId === entry.id;
                  return (
                    <AuditRow
                      key={entry.id}
                      entry={entry}
                      expanded={expanded}
                      onToggle={() => setExpandedId(expanded ? null : entry.id)}
                    />
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
        <div className="border-t border-line px-4">
          <Pagination
            page={filters.page}
            pageSize={filters.page_size}
            total={audit.data?.total ?? 0}
            hasNext={audit.data?.has_next}
            onPageChange={(page) => setFilters({ page })}
            onPageSizeChange={(pageSize) => setFilters({ page_size: pageSize })}
            className="px-0"
          />
        </div>
      </Card>
    </div>
  );
}

function AuditRow({
  entry,
  expanded,
  onToggle,
}: {
  entry: AuditEntry;
  expanded: boolean;
  onToggle: () => void;
}) {
  return (
    <>
      <tr
        className={cn('cursor-pointer', expanded && 'bg-[var(--hover-overlay)]')}
        onClick={onToggle}
      >
        <td className="w-8 align-middle">
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              onToggle();
            }}
            aria-label={expanded ? copy.collapse : copy.expand}
            aria-expanded={expanded}
            title={expanded ? copy.collapse : copy.expand}
            className="inline-flex size-5 items-center justify-center rounded-[2px] text-faint transition-colors hover:bg-panel2 hover:text-ink"
          >
            {expanded ? (
              <ChevronDown size={12} strokeWidth={1.9} />
            ) : (
              <ChevronRight size={12} strokeWidth={1.9} />
            )}
          </button>
        </td>
        <td className="tnum text-right text-faint">{entry.id}</td>
        <td>
          <span className="mono whitespace-nowrap text-[10.5px] text-muted">
            {formatDateTime(entry.created_at, { includeZone: true })}
          </span>
        </td>
        <td>
          <div className="min-w-0">
            <div className="truncate text-[11px] text-ink" title={entry.actor_name}>
              {entry.actor_name}
            </div>
            <div className="mt-0.5 flex items-center gap-1">
              <span className="mono text-[9.5px] text-faint">{entry.actor_id ?? '—'}</span>
              <Badge tone={entry.actor_role === 'admin' ? 'accent' : 'neutral'} size="sm">
                {ROLE_LABEL[entry.actor_role] ?? entry.actor_role}
              </Badge>
            </div>
          </div>
        </td>
        <td>
          <span className="mono text-[10.5px] text-ink">{entry.action}</span>
        </td>
        <td>
          <div className="flex flex-wrap items-center gap-1">
            <span className="mono text-[10px] uppercase tracking-[0.06em] text-faint">
              {entry.target_type}
            </span>
            {entry.target_ids.slice(0, 2).map((targetId) => (
              <span
                key={String(targetId)}
                className="mono max-w-[110px] truncate rounded-[2px] bg-[color-mix(in_srgb,var(--panel-2)_68%,transparent)] px-1 py-0.5 text-[9.5px] text-muted"
                title={String(targetId)}
              >
                {targetId}
              </span>
            ))}
            {entry.target_ids.length > 2 && (
              <span className="tnum text-[9.5px] text-faint">+{entry.target_ids.length - 2}</span>
            )}
          </div>
        </td>
        <td>
          <Badge tone={RESULT_TONE[entry.result] ?? 'neutral'} size="sm" dot>
            {zh.auditResult[entry.result] ?? entry.result}
          </Badge>
        </td>
        <td className="tnum text-right">{formatDurationMs(entry.duration_ms)}</td>
        <td>
          <span className="mono text-[10px] text-faint" title={entry.entry_hash}>
            {shortHash(entry.entry_hash)}
          </span>
        </td>
      </tr>
      {expanded && (
        <tr>
          <td colSpan={9} className="p-0">
            <AuditDetail entry={entry} />
          </td>
        </tr>
      )}
    </>
  );
}
