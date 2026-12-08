import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  Info,
  Play,
  Trash2,
} from 'lucide-react';
import type { PlaygroundDialect, PlaygroundLine } from '@/api/types';
import { usePlaygroundCheck } from '@/api/queries';
import { OpsApiError } from '@/api/client';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { clamp, formatInteger } from '@/lib/format';
import { severityLabel } from '@/lib/severity';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { useToast } from '@/components/ui/Toast';

const MAX_BYTES = 1024 * 1024;

const copy = {
  eyebrow: 'TOOLS · OPERATOR',
  editorTitle: 'SQL 编辑器',
  editorHint: '按方言解析；检查结果按行合并展示。',
  resultTitle: '解析结果',
  resultHint: '逐行展示规则代码、规则名称与严重级别；NULL 级别按未映射处理。',
  dialect: '方言',
  hiveSample: 'Hive 示例',
  gbaseSample: 'GBase8a 示例',
  run: '运行检查',
  clear: '清空',
  characters: (count: number) => `${formatInteger(count)} 字符`,
  bytes: (used: number) => `${formatInteger(used)} / 1 MiB`,
  lineCount: (count: number) => `${formatInteger(count)} 行`,
  limit: '1 MiB',
  limitExceeded: 'SQL 内容超过 1 MiB 上限，请精简后重试。',
  emptySql: '请输入 SQL 内容后再运行检查。',
  concurrencyNotice: '单用户并发 1 · 每分钟最多 10 次 · 上游读取超时后请缩小 SQL 范围后重试。',
  disabledNotice: '演练场已被运维开关禁用。',
  shortcut: '⌘ / Ctrl + ↵ 运行',
  running: '正在解析…',
  runningHint: '上游正在按方言执行规则检查；并发限制为 1。',
  noViolations: '未发现规则命中',
  noViolationsHint: '当前 SQL 未触发所选方言下的规则。',
  violations: '违规条目',
  parseWarnings: '解析警告',
  elapsed: '耗时',
  lines: '行数',
  busyTitle: '演练场繁忙',
  busyBody: '同一用户仅允许 1 个检查请求在途。请等待当前请求结束后重试。',
  timeoutTitle: '上游检查超时',
  timeoutBody: 'SQLFluff 检查未在时限内完成，请缩小 SQL 范围或稍后重试。',
  errorTitle: '检查失败',
  retry: '重试',
  recoveryHint: '恢复建议：拆分大文件、缩短单条 SQL，或稍后重试。',
  parseWarningNote: '上游返回的分列数量不一致，已保留原始字符串。',
  requestId: '请求 ID',
  nullSeverity: '未映射',
  noResults: '运行检查后在此查看解析结果',
  noResultsHint: '左侧输入 SQL，选择方言并点击“运行检查”。',
  newResult: '结果来自服务端合并解析，描述字段不按逗号拆分。',
  sampleLoaded: '示例 SQL 已载入',
  cleared: '已清空编辑器与结果',
  severityUnknown: '未分级',
  codes: '规则代码',
  rules: '规则名称',
  severity: '严重级别',
  description: '合并描述',
};

const SAMPLES: Record<PlaygroundDialect, { label: string; sql: string }> = {
  hive: {
    label: copy.hiveSample,
    sql: `-- Hive 示例：多表关联与关键字大小写混用
select
    a.customer_id,
    b.account_no,
    B.balance
from customer_account a, account_balance b
where a.account_no = b.account_no
  and b.status = 'ACTIVE'
order by a.customer_id
`,
  },
  gbase8a: {
    label: copy.gbaseSample,
    sql: `-- GBase8a 示例：SELECT * 与缺失终止符
SELECT *
FROM fact_transaction t
WHERE t.txn_date >= '2026-01-01'
  AND t.amount > 0
`,
  },
};

const DIALECT_OPTIONS = [
  { value: 'hive', label: 'hive' },
  { value: 'gbase8a', label: 'gbase8a' },
];

function errorText(error: unknown): string {
  if (error instanceof OpsApiError) {
    const known = zh.errors[error.code as keyof typeof zh.errors];
    return typeof known === 'string' ? known : error.message;
  }
  return error instanceof Error ? error.message : zh.errors.UNKNOWN;
}

function SeverityPill({ level }: { level: string | null }) {
  if (!level) {
    return (
      <Badge tone="muted" size="sm" title="severity_level = NULL → UNKNOWN / 未映射">
        {copy.nullSeverity}
      </Badge>
    );
  }
  return (
    <Badge severity={level} size="sm">
      {severityLabel(level)}
    </Badge>
  );
}

function LineBlock({ line }: { line: PlaygroundLine }) {
  return (
    <div className="px-4 py-3">
      <div className="flex items-start gap-3">
        <span className="mono tnum w-9 shrink-0 pt-0.5 text-right text-[11px] text-faint">
          {line.line_no}
        </span>
        <div className="min-w-0 flex-1 space-y-2">
          {line.codes.length === 0 ? (
            <div className="text-[11px] text-faint">—</div>
          ) : (
            <div className="space-y-1.5">
              {line.codes.map((code, index) => (
                <div key={`${code}-${index}`} className="flex flex-wrap items-center gap-2">
                  <Badge tone="neutral" mono size="sm">
                    {code}
                  </Badge>
                  <span className="mono max-w-[260px] truncate text-[10px] text-faint" title={line.rules[index] ?? undefined}>
                    {line.rules[index] ?? '—'}
                  </span>
                  <SeverityPill level={line.severity_levels[index] ?? null} />
                </div>
              ))}
            </div>
          )}
          {line.description_merged && (
            <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed text-muted">
              {line.description_merged}
            </p>
          )}
          {line.parse_warning && (
            <div className="flex items-start gap-1.5 rounded-[3px] border border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-warn-soft px-2 py-1.5 text-[10px] leading-relaxed text-warn-ink">
              <AlertTriangle size={10} strokeWidth={1.9} className="mt-0.5 shrink-0" />
              {line.parse_warning}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function PlaygroundPage() {
  const auth = useAuth();
  const { toast } = useToast();
  const [dialect, setDialect] = useState<PlaygroundDialect>('hive');
  const [sql, setSql] = useState('');
  const check = usePlaygroundCheck();

  const encoder = useMemo(() => new TextEncoder(), []);
  const bytes = useMemo(() => encoder.encode(sql).length, [encoder, sql]);
  const overLimit = bytes > MAX_BYTES;
  const usagePercent = clamp((bytes / MAX_BYTES) * 100, 0, 100);
  const disabled = auth.meta?.playground_enabled === false;

  const runCheck = () => {
    if (!sql.trim()) {
      toast({ title: copy.emptySql, variant: 'warning' });
      return;
    }
    if (overLimit) {
      toast({ title: copy.limitExceeded, variant: 'error' });
      return;
    }
    check.mutate({ sql_content: sql, dialect });
  };

  const loadSample = (nextDialect: PlaygroundDialect) => {
    setDialect(nextDialect);
    setSql(SAMPLES[nextDialect].sql);
    check.reset();
    toast({ title: copy.sampleLoaded, description: SAMPLES[nextDialect].label, variant: 'info' });
  };

  const clearAll = () => {
    setSql('');
    check.reset();
    toast({ title: copy.cleared, variant: 'info' });
  };

  const result = check.data;
  const error = check.error;
  const isBusy = error instanceof OpsApiError && error.code === 'PLAYGROUND_BUSY';
  const isTimeout =
    error instanceof OpsApiError &&
    (error.code === 'UPSTREAM_TIMEOUT' || error.status === 504);
  const violationCount = (result?.lines ?? []).reduce((sum, line) => sum + line.codes.length, 0);

  return (
    <div className="page">
      <div className="page-header flex-wrap">
        <div className="min-w-0">
          <div className="eyebrow">{copy.eyebrow}</div>
          <h1 className="page-title">{zh.pages.playground.title}</h1>
          <p className="page-desc">{zh.pages.playground.description}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Badge tone="neutral" mono>
            T3 · ON DEMAND
          </Badge>
          <Button
            variant="primary"
            size="md"
            loading={check.isPending}
            disabled={disabled || overLimit}
            leadingIcon={check.isPending ? undefined : <Play size={13} strokeWidth={2} />}
            onClick={runCheck}
          >
            {copy.run}
          </Button>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.06fr)_minmax(0,1fr)] xl:items-start">
        <Card className="overflow-hidden">
          <CardHeader
            eyebrow="SQL WORKBENCH"
            title={copy.editorTitle}
            description={copy.editorHint}
            actions={
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  value={dialect}
                  onChange={(event) => {
                    setDialect(event.target.value as PlaygroundDialect);
                    check.reset();
                  }}
                  options={DIALECT_OPTIONS}
                  aria-label={copy.dialect}
                  containerClassName="w-[118px]"
                  mono
                  disabled={check.isPending}
                />
                <Button
                  variant="ghost"
                  size="sm"
                  leadingIcon={<Trash2 size={11} strokeWidth={1.9} />}
                  onClick={clearAll}
                  disabled={check.isPending || (!sql && !result && !error)}
                >
                  {copy.clear}
                </Button>
              </div>
            }
          />
          <CardContent className="pt-1">
            {disabled && (
              <div
                role="alert"
                className="mb-3 flex items-start gap-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft px-2.5 py-2 text-[10.5px] text-warn-ink"
              >
                <Info size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
                {copy.disabledNotice}
              </div>
            )}

            <div className="mb-2 flex flex-wrap items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => loadSample('hive')}
                disabled={disabled || check.isPending}
              >
                {copy.hiveSample}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => loadSample('gbase8a')}
                disabled={disabled || check.isPending}
              >
                {copy.gbaseSample}
              </Button>
              <span className="ml-auto inline-flex items-center gap-2 text-[10px] text-faint">
                <span className="kbd">{copy.shortcut}</span>
              </span>
            </div>

            <div className="relative">
              <textarea
                value={sql}
                onChange={(event) => setSql(event.target.value)}
                onKeyDown={(event) => {
                  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                    event.preventDefault();
                    if (!disabled && !check.isPending) runCheck();
                  }
                }}
                placeholder={`-- 粘贴或输入 SQL（${dialect}）\nSELECT 1;`}
                spellCheck={false}
                autoComplete="off"
                aria-label="SQL 内容"
                disabled={disabled}
                className={cn(
                  'mono min-h-[420px] w-full resize-y rounded-[4px] border bg-panel px-3 py-2.5 text-[12px] leading-[1.65] text-ink outline-none transition-colors duration-[140ms] placeholder:text-faint',
                  'border-line-strong focus:border-accent focus:ring-2 focus:ring-accent-soft',
                  overLimit && 'border-danger focus:border-danger',
                  disabled && 'cursor-not-allowed opacity-55',
                )}
              />
            </div>

            <div className="mt-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[10px]">
                <span className="tnum text-faint">
                  {copy.characters(sql.length)} · {copy.bytes(bytes)}
                </span>
                <span className={cn('tnum', overLimit ? 'text-danger-ink' : 'text-faint')}>
                  {copy.lineCount(sql.length === 0 ? 0 : sql.split(/\r?\n/).length)} · 上限 {copy.limit}
                </span>
              </div>
              <div className="mt-1.5 h-[3px] overflow-hidden rounded-full bg-[var(--track)]">
                <div
                  className={cn(
                    'h-full rounded-full transition-[width] duration-[140ms]',
                    overLimit ? 'bg-danger' : usagePercent >= 80 ? 'bg-warn' : 'bg-accent',
                  )}
                  style={{ width: `${usagePercent}%` }}
                />
              </div>
            </div>

            <div className="mt-3 flex items-start gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_40%,transparent)] px-2.5 py-2 text-[10px] leading-relaxed text-faint">
              <Info size={11} strokeWidth={1.9} className="mt-0.5 shrink-0" />
              {copy.concurrencyNotice}
            </div>
          </CardContent>
        </Card>

        <Card className="overflow-hidden">
          <CardHeader
            eyebrow="PARSED VIOLATIONS"
            title={copy.resultTitle}
            description={copy.resultHint}
            actions={
              result ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="accent" size="sm" mono>
                    {result.dialect}
                  </Badge>
                  <Badge tone="neutral" size="sm">
                    {copy.elapsed} {formatInteger(result.elapsed_ms)} ms
                  </Badge>
                </div>
              ) : undefined
            }
          />

          {check.isPending ? (
            <div className="space-y-3 p-4">
              <div className="flex items-center gap-2 text-[10px] text-faint">
                <span className="live-dot" aria-hidden="true" />
                {copy.running}
              </div>
              <p className="text-[10.5px] text-faint">{copy.runningHint}</p>
              <Skeleton className="h-14 w-full" />
              <Skeleton className="h-20 w-full" />
              <Skeleton className="h-20 w-full" />
            </div>
          ) : error ? (
            <div className="p-4">
              <div
                role="alert"
                className={cn(
                  'rounded-[5px] border px-3.5 py-3',
                  isBusy || isTimeout
                    ? 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft'
                    : 'border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft',
                )}
              >
                <div className="flex items-start gap-2.5">
                  <AlertTriangle
                    size={15}
                    strokeWidth={1.9}
                    className={cn(
                      'mt-0.5 shrink-0',
                      isBusy || isTimeout ? 'text-warn-ink' : 'text-danger-ink',
                    )}
                  />
                  <div className="min-w-0">
                    <div
                      className={cn(
                        'text-[12.5px] font-medium',
                        isBusy || isTimeout ? 'text-warn-ink' : 'text-danger-ink',
                      )}
                    >
                      {isBusy ? copy.busyTitle : isTimeout ? copy.timeoutTitle : copy.errorTitle}
                    </div>
                    <p className="mt-1 text-[11px] leading-relaxed text-muted">
                      {isBusy ? copy.busyBody : isTimeout ? copy.timeoutBody : errorText(error)}
                    </p>
                    {error instanceof OpsApiError && (
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-[9.5px] text-faint">
                        <span className="mono rounded-[2px] bg-[color-mix(in_srgb,var(--panel-2)_70%,transparent)] px-1.5 py-0.5">
                          {error.code}
                        </span>
                        {error.requestId && (
                          <span className="mono truncate" title={error.requestId}>
                            {copy.requestId} {error.requestId}
                          </span>
                        )}
                      </div>
                    )}
                    {(isBusy || isTimeout) && (
                      <p className="mt-2 text-[10px] leading-relaxed text-faint">{copy.recoveryHint}</p>
                    )}
                    <Button
                      variant="secondary"
                      size="sm"
                      className="mt-3"
                      onClick={runCheck}
                      loading={check.isPending}
                    >
                      {copy.retry}
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          ) : result ? (
            <div className="max-h-[760px] overflow-y-auto">
              <div className="grid grid-cols-2 gap-px border-b border-line bg-line sm:grid-cols-4">
                <div className="bg-panel px-3 py-2.5">
                  <div className="eyebrow">{copy.lines}</div>
                  <div className="tnum mt-1 text-[16px] text-ink">{formatInteger(result.line_count)}</div>
                </div>
                <div className="bg-panel px-3 py-2.5">
                  <div className="eyebrow">{copy.violations}</div>
                  <div
                    className={cn(
                      'tnum mt-1 text-[16px]',
                      violationCount > 0 ? 'text-warn-ink' : 'text-ok-ink',
                    )}
                  >
                    {formatInteger(violationCount)}
                  </div>
                </div>
                <div className="bg-panel px-3 py-2.5">
                  <div className="eyebrow">{copy.parseWarnings}</div>
                  <div
                    className={cn(
                      'tnum mt-1 text-[16px]',
                      result.parse_warnings.length > 0 ? 'text-warn-ink' : 'text-ink',
                    )}
                  >
                    {formatInteger(result.parse_warnings.length)}
                  </div>
                </div>
                <div className="bg-panel px-3 py-2.5">
                  <div className="eyebrow">{copy.elapsed}</div>
                  <div className="mono tnum mt-1 text-[13px] text-ink">
                    {formatInteger(result.elapsed_ms)} ms
                  </div>
                </div>
              </div>

              {result.parse_warnings.length > 0 && (
                <div className="border-b border-[color-mix(in_srgb,var(--warn)_24%,transparent)] bg-warn-soft px-4 py-2.5">
                  <div className="flex items-start gap-2">
                    <AlertTriangle size={12} strokeWidth={1.9} className="mt-0.5 shrink-0 text-warn-ink" />
                    <div className="min-w-0">
                      <div className="text-[11px] font-medium text-warn-ink">{copy.parseWarnings}</div>
                      <p className="mt-0.5 text-[10px] leading-relaxed text-warn-ink">
                        {copy.parseWarningNote}
                      </p>
                      <ul className="mt-1.5 space-y-0.5">
                        {result.parse_warnings.map((warning, index) => (
                          <li key={index} className="mono break-words text-[10px] leading-relaxed text-warn-ink">
                            {warning}
                          </li>
                        ))}
                      </ul>
                    </div>
                  </div>
                </div>
              )}

              {result.lines.length === 0 ? (
                <EmptyState
                  icon={<CheckCircle2 size={16} strokeWidth={1.7} />}
                  title={copy.noViolations}
                  description={copy.noViolationsHint}
                />
              ) : (
                <div className="divide-y divide-line">
                  {result.lines.map((line) => (
                    <LineBlock key={line.line_no} line={line} />
                  ))}
                </div>
              )}

              <div className="border-t border-line px-4 py-2 text-[10px] text-faint">
                {copy.newResult}
              </div>
            </div>
          ) : (
            <EmptyState
              icon={<FileCode2 size={16} strokeWidth={1.7} />}
              title={copy.noResults}
              description={copy.noResultsHint}
            />
          )}
        </Card>
      </div>
    </div>
  );
}
