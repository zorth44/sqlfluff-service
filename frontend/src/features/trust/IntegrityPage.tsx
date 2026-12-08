import { useMemo } from 'react';
import { AlertTriangle, Clock, Info, RefreshCw, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { ClockInfo, IntegrityCheck, IntegrityCheckId } from '@/api/types';
import { useIntegrity, useIntegrityClock, useRunIntegrity } from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';
import { ClockSkewPanel } from '@/components/domain/ClockSkewPanel';
import { IntegrityCheckCard } from '@/components/domain/IntegrityCheckCard';
import { FreshnessBadge } from '@/components/shell/FreshnessBadge';

const copy = {
  eyebrow: 'TRUST · 自检',
  run: '立即巡检',
  running: '巡检中…',
  lastRun: '最近一次检查',
  neverRun: '尚未运行',
  overall: '整体健康',
  checksPassed: '通过检查',
  findings: '发现总数',
  checksCount: (passed: number, total: number) => `${formatInteger(passed)} / ${formatInteger(total)}`,
  clean: '全部检查通过',
  findingsLabel: (count: number) => `${formatInteger(count)} 项检查存在发现`,
  unknown: '尚未运行',
  failed: '巡检失败',
  runningLabel: '巡检进行中',
  criticalSection: '不可回收状态 · CRITICAL',
  criticalNote: '两项不可回收租约状态需要人工介入，无法由 Worker 自动回收。',
  criticalClear: '两项不可回收检查均未发现异常。',
  criticalFindings: (count: number) => `发现 ${formatInteger(count)} 条不可回收状态，需要人工介入。`,
  remainingSection: '其余检查',
  clockSection: '时钟与偏移',
  clockUnavailable: '时钟诊断不可用',
  clockUnavailableHint: '源库或控制台时钟信息暂不可用；持续时间仍以服务端计算值为准。',
  cardMissing: '本次运行未返回该项检查',
  cardMissingHint: '检查可能因数据源不可用或后端版本差异缺席；请结合巡检状态判断。',
  loadFailed: '完整性数据加载失败',
  retry: '重试',
  runFailed: '巡检触发失败',
  runFailedDescription: '巡检未完成，请检查数据源连接或后端日志。',
  runDone: '巡检完成',
  runDoneClean: '全部检查通过，未发现异常。',
  runDoneFindings: (count: number) => `${formatInteger(count)} 项检查存在发现，请查看结果卡片。`,
  operatorOnly: '仅操作员或管理员可触发巡检',
  mutationsDisabled: '写操作已被运维开关禁用',
  note: '检查结果缓存 5 分钟；手动巡检会立即重跑并写入审计。',
  overallBadge: {
    clean: '健康',
    findings: '存在发现',
    failed: '失败',
    running: '巡检中',
    unknown: '未知',
  },
};

const CRITICAL_IDS: IntegrityCheckId[] = [
  'unreclaimable_task_lease',
  'unreclaimable_expansion_lease',
];

const REMAINING_IDS: IntegrityCheckId[] = [
  'stuck_expansion',
  'finalizing_lag',
  'success_without_result_path',
  'severity_counter_mismatch',
  'violation_job_mismatch',
];

const CHECK_TITLES = zh.integrity.checks as unknown as Record<string, string>;

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function checkHasError(check: IntegrityCheck): boolean {
  return typeof (check as unknown as { error?: unknown }).error === 'string';
}

/** Map backend `warning` to the canonical MAJOR pill; critical maps unchanged. */
function normaliseSeverity(check: IntegrityCheck): IntegrityCheck {
  if (check.severity === 'warning' || check.severity === 'warn') {
    return { ...check, severity: 'MAJOR' };
  }
  return check;
}

function MissingCheckCard({ id }: { id: IntegrityCheckId }) {
  return (
    <Card className="relative overflow-hidden">
      <span aria-hidden="true" className="absolute inset-x-0 top-0 h-[2px] bg-line-strong" />
      <div className="p-3.5 pt-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-[12.5px] font-semibold leading-tight text-ink">
              {CHECK_TITLES[id] ?? id}
            </h3>
            <div className="mono mt-1 text-[10px] uppercase tracking-[0.1em] text-faint">{id}</div>
          </div>
          <Badge tone="muted" dot>
            {copy.cardMissing}
          </Badge>
        </div>
        <p className="mt-2.5 text-[10.5px] leading-relaxed text-muted">{copy.cardMissingHint}</p>
      </div>
    </Card>
  );
}

export default function IntegrityPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const integrity = useIntegrity();
  const clock = useIntegrityClock();
  const run = useRunIntegrity();

  const canRun =
    auth.hasRole('operator') && (auth.meta?.mutations_enabled ?? true);
  const runBlockedReason = !auth.hasRole('operator')
    ? copy.operatorOnly
    : auth.meta?.mutations_enabled === false
      ? copy.mutationsDisabled
      : undefined;

  const checks = useMemo(() => integrity.data?.checks ?? [], [integrity.data]);
  const byId = useMemo(() => {
    const map = new Map<string, IntegrityCheck>();
    for (const check of checks) map.set(String(check.id), normaliseSeverity(check));
    return map;
  }, [checks]);

  const findings = checks.filter((check) => check.count > 0).length;
  const totalFindings = checks.reduce((sum, check) => sum + check.count, 0);
  const passed = checks.filter((check) => check.count === 0 && !checkHasError(check)).length;
  const checkErrors = checks.filter(checkHasError).length;
  const criticalTotal = CRITICAL_IDS.reduce(
    (sum, id) => sum + (byId.get(id)?.count ?? 0),
    0,
  );

  const clockData: ClockInfo | null = clock.data ?? integrity.data?.clock ?? null;

  const overall = useMemo(() => {
    if (!integrity.data) return { tone: 'muted' as const, label: copy.unknown };
    if (integrity.data.status === 'failed') {
      return { tone: 'danger' as const, label: copy.failed };
    }
    if (integrity.data.status === 'running') {
      return { tone: 'accent' as const, label: copy.runningLabel };
    }
    if (findings > 0) {
      return { tone: 'warn' as const, label: copy.findingsLabel(findings) };
    }
    if (checkErrors > 0) {
      return {
        tone: 'warn' as const,
        label: `${formatInteger(checkErrors)} 项检查未能完成`,
      };
    }
    if (checks.length > 0) {
      return { tone: 'ok' as const, label: copy.clean };
    }
    return { tone: 'muted' as const, label: copy.unknown };
  }, [integrity.data, findings, checkErrors, checks.length]);

  const handleRun = () => {
    run.mutate(undefined, {
      onSuccess: (result) => {
        void integrity.refetch();
        void clock.refetch();
        if (result.status === 'failed') {
          toast({ title: copy.failed, description: copy.runFailedDescription, variant: 'error' });
          return;
        }
        const resultFindings = result.checks.filter((check) => check.count > 0).length;
        toast({
          title: copy.runDone,
          description:
            resultFindings > 0 ? copy.runDoneFindings(resultFindings) : copy.runDoneClean,
          variant: resultFindings > 0 ? 'warning' : 'success',
        });
      },
      onError: (error) => {
        toast({ title: copy.runFailed, description: errorText(error), variant: 'error' });
      },
    });
  };

  const lastRun = integrity.data?.finished_at ?? integrity.data?.started_at ?? null;

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.integrity.title}</h1>
          <p className="page-desc">{zh.pages.integrity.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <FreshnessBadge freshness={integrity.data?.freshness} tier="T3" />
          <Button
            variant="primary"
            loading={run.isPending}
            disabled={!canRun}
            title={runBlockedReason}
            leadingIcon={run.isPending ? undefined : <RefreshCw size={13} strokeWidth={1.9} />}
            onClick={handleRun}
          >
            {run.isPending ? copy.running : copy.run}
          </Button>
        </div>
      </div>

      {integrity.isPending ? (
        <div className="space-y-4">
          <Card>
            <div className="grid gap-2 p-4 sm:grid-cols-4">
              {Array.from({ length: 4 }, (_, index) => (
                <Skeleton key={index} className="h-[58px] w-full" />
              ))}
            </div>
          </Card>
          <Skeleton className="h-[220px] w-full" />
          <div className="grid gap-3 lg:grid-cols-2">
            <Skeleton className="h-[210px] w-full" />
            <Skeleton className="h-[210px] w-full" />
          </div>
        </div>
      ) : integrity.isError ? (
        <Card>
          <EmptyState
            icon={<AlertTriangle size={16} strokeWidth={1.7} />}
            title={copy.loadFailed}
            description={errorText(integrity.error)}
            action={
              <Button variant="secondary" size="sm" onClick={() => void integrity.refetch()}>
                {copy.retry}
              </Button>
            }
          />
        </Card>
      ) : integrity.data ? (
        <div className="space-y-4">
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-stretch gap-px bg-line">
              <div className="flex min-w-[220px] flex-1 items-center gap-3 bg-panel px-4 py-3.5">
                <span
                  className={cn(
                    'flex size-9 shrink-0 items-center justify-center rounded-[5px] border',
                    overall.tone === 'ok'
                      ? 'border-[color-mix(in_srgb,var(--ok)_32%,transparent)] bg-ok-soft text-ok-ink'
                      : overall.tone === 'warn'
                        ? 'border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft text-warn-ink'
                        : overall.tone === 'danger'
                          ? 'border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft text-danger-ink'
                          : 'border-line bg-panel2 text-muted',
                  )}
                >
                  {overall.tone === 'ok' ? (
                    <ShieldCheck size={17} strokeWidth={1.8} />
                  ) : overall.tone === 'danger' ? (
                    <ShieldAlert size={17} strokeWidth={1.8} />
                  ) : (
                    <Info size={17} strokeWidth={1.8} />
                  )}
                </span>
                <div className="min-w-0">
                  <div className="eyebrow">{copy.overall}</div>
                  <div className="mt-1 text-[13px] font-medium text-ink">{overall.label}</div>
                  <div className="mt-0.5 text-[10px] text-faint">
                    {copy.lastRun} · {lastRun ? formatDateTime(lastRun, { includeZone: true }) : copy.neverRun}
                  </div>
                </div>
              </div>
              <div className="min-w-[130px] flex-1 bg-panel px-4 py-3.5">
                <div className="eyebrow">{copy.checksPassed}</div>
                <div className="tnum mt-1.5 text-[20px] font-medium leading-none text-ink">
                  {checks.length > 0 ? copy.checksCount(passed, checks.length) : '—'}
                </div>
                <div className="mt-1 text-[10px] text-faint">7 项固定检查</div>
              </div>
              <div className="min-w-[130px] flex-1 bg-panel px-4 py-3.5">
                <div className="eyebrow">{copy.findings}</div>
                <div
                  className={cn(
                    'tnum mt-1.5 text-[20px] font-medium leading-none',
                    totalFindings > 0 ? 'text-warn-ink' : 'text-ok-ink',
                  )}
                >
                  {formatInteger(totalFindings)}
                </div>
                <div className="mt-1 text-[10px] text-faint">所有检查计数之和</div>
              </div>
              <div className="min-w-[150px] flex-1 bg-panel px-4 py-3.5">
                <div className="eyebrow">CRITICAL</div>
                <div
                  className={cn(
                    'tnum mt-1.5 text-[20px] font-medium leading-none',
                    criticalTotal > 0 ? 'text-danger-ink' : 'text-ok-ink',
                  )}
                >
                  {formatInteger(criticalTotal)}
                </div>
                <div className="mt-1 text-[10px] text-faint">不可回收状态</div>
              </div>
              <div className="flex min-w-[160px] items-center justify-end bg-panel px-4 py-3.5">
                <Badge tone={overall.tone === 'accent' ? 'accent' : overall.tone} dot>
                  {overall.label}
                </Badge>
              </div>
            </div>
            <div className="border-t border-line px-4 py-2 text-[10px] text-faint">{copy.note}</div>
            {checkErrors > 0 && (
              <div className="flex items-start gap-2 border-t border-[color-mix(in_srgb,var(--warn)_24%,transparent)] bg-warn-soft px-4 py-2 text-[10.5px] leading-relaxed text-warn-ink">
                <AlertTriangle size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                {formatInteger(checkErrors)} 项检查因数据源不可用或执行错误未完成；结果可能不完整。
              </div>
            )}
          </Card>

          <section>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="eyebrow">CLOCK · T0</div>
                <div className="mt-0.5 text-[10px] text-faint">
                  源库会话时区、Python UTC 与 canary 抽样
                </div>
              </div>
              <FreshnessBadge tier="T0" />
            </div>
            {clockData ? (
              <ClockSkewPanel clock={clockData} />
            ) : clock.isError ? (
              <Card>
                <EmptyState
                  compact
                  icon={<Clock size={15} strokeWidth={1.7} />}
                  title={copy.clockUnavailable}
                  description={copy.clockUnavailableHint}
                  action={
                    <Button variant="secondary" size="sm" onClick={() => void clock.refetch()}>
                      {copy.retry}
                    </Button>
                  }
                />
              </Card>
            ) : (
              <Skeleton className="h-[220px] w-full" />
            )}
          </section>

          <section>
            <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
              <div>
                <div className="eyebrow text-danger-ink">{copy.criticalSection}</div>
                <p className="mt-1 max-w-[80ch] text-[11px] leading-relaxed text-muted">
                  {copy.criticalNote}
                </p>
              </div>
              <Badge tone={criticalTotal > 0 ? 'danger' : 'ok'} dot>
                {criticalTotal > 0 ? copy.criticalFindings(criticalTotal) : copy.criticalClear}
              </Badge>
            </div>
            <div className="grid gap-3 lg:grid-cols-2">
              {CRITICAL_IDS.map((id) => {
                const check = byId.get(id);
                return check ? (
                  <IntegrityCheckCard key={id} check={check} />
                ) : (
                  <MissingCheckCard key={id} id={id} />
                );
              })}
            </div>
          </section>

          <section>
            <div className="mb-2 flex items-end justify-between gap-2">
              <div className="eyebrow">{copy.remainingSection}</div>
              <span className="text-[10px] text-faint">
                {formatInteger(Math.max(0, checks.length - 2))} 项附加检查
              </span>
            </div>
            <div className="grid gap-3 lg:grid-cols-2 xl:grid-cols-3">
              {REMAINING_IDS.map((id) => {
                const check = byId.get(id);
                return check ? (
                  <IntegrityCheckCard key={id} check={check} />
                ) : (
                  <MissingCheckCard key={id} id={id} />
                );
              })}
            </div>
          </section>
        </div>
      ) : null}
    </div>
  );
}
