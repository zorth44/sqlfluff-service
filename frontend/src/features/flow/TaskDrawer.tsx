import { useEffect, useId, useState, type ReactNode } from 'react';
import { Lock, X } from 'lucide-react';
import { useTask, useTaskLintResult, useTaskViolations } from '@/api/queries';
import { useAuth } from '@/auth/AuthProvider';
import type { ViolationItem } from '@/api/types';
import { Badge, taskStatusTone, type BadgeTone } from '@/components/ui/Badge';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { MaskedField } from '@/components/data/MaskedField';
import { SeverityBar } from '@/components/data/SeverityBar';
import { SkeletonRows } from '@/components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/Tabs';
import { LeaseCountdown } from '@/components/domain/LeaseCountdown';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { EMPTY, formatDurationMs, formatDurationSec, formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { severityLabel, toSeverityCode } from '@/lib/severity';
import { describeError } from './shared';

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

export interface TaskDrawerProps {
  taskId: string | null;
  jobId: string;
  onClose: () => void;
}

/**
 * Task detail surface. Opened from JobDetailDrawer; rendered as a modal so
 * the inspector's Escape handler yields to it cleanly (`data-ops-modal`).
 */
export function TaskDrawer({ taskId, jobId, onClose }: TaskDrawerProps) {
  const auth = useAuth();
  const canReadSql = auth.hasPermission('read.sql_text');
  const baseId = useId();
  const titleId = `${baseId}-task-title`;

  const [tab, setTab] = useState<'violations' | 'lint'>('violations');
  const [includeAppealed, setIncludeAppealed] = useState(false);

  const taskQuery = useTask(taskId);
  const task = taskQuery.data;

  const violationsQuery = useTaskViolations(
    taskId,
    { include_appealed: includeAppealed, page_size: 100 },
    { enabled: Boolean(taskId) && tab === 'violations' },
  );

  const lintQuery = useTaskLintResult(taskId, {
    enabled: Boolean(taskId) && tab === 'lint' && canReadSql,
  });

  useEffect(() => {
    setTab('violations');
    setIncludeAppealed(false);
  }, [taskId]);

  const open = Boolean(taskId);
  const violations = violationsQuery.data?.items ?? [];

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose();
      }}
      labelledBy={titleId}
      className="max-w-[760px]"
    >
      <header className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0">
          <div className="eyebrow">FLOW · TASK FILE</div>
          <h2
            id={titleId}
            className="mono mt-1 truncate text-[13px] font-semibold leading-snug text-ink"
          >
            {task?.file_name ?? taskId ?? '任务文件'}
          </h2>
          <div className="mono mt-1 truncate text-[10px] text-faint">
            {taskId ?? EMPTY} · job {task?.job_id ?? jobId}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label={zh.common.close}
          title={zh.common.close}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-[3px] text-faint transition-colors duration-[140ms] hover:bg-panel2 hover:text-ink"
        >
          <X size={14} strokeWidth={1.8} />
        </button>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {taskQuery.isLoading && !task ? (
          <SkeletonRows rows={7} />
        ) : taskQuery.isError && !task ? (
          <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-3 py-2.5 text-[11px] text-danger-ink">
            {describeError(taskQuery.error)}
          </div>
        ) : !task ? (
          <EmptyState compact title="任务不存在" description="该 task_id 不在源库中，或已被清理。" />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone={taskStatusTone(task.status)} size="sm" dot={task.status === 'IN_PROGRESS'} title={task.status}>
                {zh.status.task[task.status]}
              </Badge>
              {task.failure_class && (
                <Badge tone={FAILURE_TONE[task.failure_class] ?? 'neutral'} size="sm">
                  <span className="mono">{task.failure_class}</span>
                  <span className="ml-1 text-[9.5px]">{failureLabel(task.failure_class)}</span>
                </Badge>
              )}
              {task.retry_count > 0 && (
                <Badge tone="neutral" size="sm">
                  重试 {formatInteger(task.retry_count)}
                </Badge>
              )}
            </div>

            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2.5 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_45%,transparent)] px-3 py-2.5">
              <MetaRow label={zh.job.taskId} mono>
                {task.task_id}
              </MetaRow>
              <MetaRow label={zh.job.jobId} mono>
                {task.job_id}
              </MetaRow>
              <MetaRow label={zh.job.worker} mono>
                {task.worker_id ?? EMPTY}
              </MetaRow>
              <MetaRow label={zh.job.attempts}>
                {formatInteger(task.attempt_count)} 次 · 重试 {formatInteger(task.retry_count)}
              </MetaRow>
              <MetaRow label={zh.job.sqlLines}>{formatInteger(task.sql_lines)}</MetaRow>
              <MetaRow label={zh.job.queueWait}>{formatDurationMs(task.queue_wait_ms)}</MetaRow>
              <MetaRow label={zh.job.processing}>{formatDurationMs(task.processing_ms)}</MetaRow>
              <MetaRow label={zh.job.createdAt} mono>
                {formatDateTime(task.src_created_at)}
              </MetaRow>
              <MetaRow label="开始时间" mono>
                {formatDateTime(task.started_at)}
              </MetaRow>
              <MetaRow label="完成时间" mono>
                {formatDateTime(task.finished_at)}
              </MetaRow>
              <MetaRow label={zh.lease.remaining}>
                {task.status === 'IN_PROGRESS' ? (
                  <LeaseCountdown seconds={task.lease_remaining_s} compact />
                ) : (
                  <span className="text-faint">{EMPTY}</span>
                )}
              </MetaRow>
              <MetaRow label="下次尝试">
                {task.next_attempt_in_s !== null && task.next_attempt_in_s !== undefined
                  ? formatDurationSec(task.next_attempt_in_s)
                  : EMPTY}
              </MetaRow>
            </dl>
            <p className="mt-1.5 text-[10px] leading-relaxed text-faint">
              排队等待与处理耗时为服务端字段（queue_wait_ms / processing_ms），前端不做时间差。
            </p>

            {task.severity && (
              <div className="mt-3 rounded-[4px] border border-line px-2.5 py-2">
                <div className="mb-1.5 flex items-center justify-between text-[10px] text-faint">
                  <span>{zh.data.severityBreakdown}</span>
                  <span className="tnum text-muted">{formatInteger(task.total_violations)}</span>
                </div>
                <SeverityBar counts={task.severity} height={5} legend="compact" />
              </div>
            )}

            {(task.error_message || task.last_error) && (
              <div className="mt-3">
                <div className="eyebrow mb-1">{zh.job.rawError}</div>
                <pre className="panel-inset mono max-h-36 overflow-auto whitespace-pre-wrap break-words p-2.5 text-[10.5px] leading-relaxed text-muted">
                  {task.error_message ?? task.last_error}
                </pre>
              </div>
            )}

            <Tabs
              value={tab}
              onValueChange={(next) => setTab(next === 'lint' ? 'lint' : 'violations')}
              className="mt-4"
            >
              <TabsList>
                <TabsTrigger value="violations">违规明细</TabsTrigger>
                {canReadSql && <TabsTrigger value="lint">Lint 结果</TabsTrigger>}
              </TabsList>

              <TabsContent value="violations" className="pt-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[10px] text-faint">
                    {violationsQuery.data
                      ? `已载入 ${formatInteger(violations.length)} 条${violationsQuery.data.has_next ? '（仅前 100 条）' : ''}`
                      : '逐条违规与 SQL 行'}
                  </span>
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
                </div>

                {violationsQuery.isLoading && !violationsQuery.data ? (
                  <SkeletonRows rows={5} />
                ) : violationsQuery.isError && !violationsQuery.data ? (
                  <div className="rounded-[4px] border border-line bg-panel2 px-3 py-2 text-[11px] text-muted">
                    {describeError(violationsQuery.error)}
                  </div>
                ) : violations.length === 0 ? (
                  <EmptyState
                    compact
                    title={zh.data.noViolations}
                    description={includeAppealed ? '该任务没有违规记录。' : '该任务没有未申诉的违规记录。'}
                  />
                ) : (
                  <ul className="overflow-hidden rounded-[4px] border border-line">
                    {violations.map((violation) => (
                      <ViolationRow
                        key={violation.violation_id}
                        violation={violation}
                        canReadSql={canReadSql}
                      />
                    ))}
                  </ul>
                )}
              </TabsContent>

              {canReadSql && (
                <TabsContent value="lint" className="pt-3">
                  {lintQuery.isLoading ? (
                    <SkeletonRows rows={6} />
                  ) : lintQuery.isError && !lintQuery.data ? (
                    <div className="rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-3 py-2.5 text-[11px] leading-relaxed text-warn-ink">
                      {describeError(lintQuery.error)}
                    </div>
                  ) : !lintQuery.data ? (
                    <EmptyState compact title="无 Lint 结果" description="上游未返回该任务的 lint 结果。" />
                  ) : (
                    <>
                      {lintQuery.data.parse_warnings.length > 0 && (
                        <div className="mb-2 rounded-[4px] border border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft px-2.5 py-2 text-[10.5px] leading-relaxed text-warn-ink">
                          {lintQuery.data.parse_warnings.join(' · ')}
                        </div>
                      )}
                      <div className="max-h-[340px] overflow-auto rounded-[4px] border border-line">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th scope="col">行</th>
                              <th scope="col">规则码</th>
                              <th scope="col">严重级别</th>
                              <th scope="col">说明</th>
                            </tr>
                          </thead>
                          <tbody>
                            {lintQuery.data.lines.map((line) => (
                              <tr key={line.line_no}>
                                <td className="mono text-right text-[10px]">{line.line_no}</td>
                                <td className="mono text-[10px] text-ink">
                                  {line.codes.length > 0 ? line.codes.join(', ') : EMPTY}
                                </td>
                                <td className="mono text-[10px]">
                                  {line.severity_levels.length > 0
                                    ? line.severity_levels.map((level) => level ?? 'null').join(', ')
                                    : EMPTY}
                                </td>
                                <td className="max-w-[360px] text-[10.5px] leading-relaxed">
                                  {line.description_merged || EMPTY}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      <p className="mt-2 flex items-center gap-1.5 text-[10px] text-faint">
                        <Lock size={10} strokeWidth={1.9} aria-hidden="true" />
                        结果通过服务端代理读取；解析告警单独展示，不拆分明细字段。
                      </p>
                    </>
                  )}
                </TabsContent>
              )}
            </Tabs>
          </>
        )}
      </div>
    </Dialog>
  );
}

function MetaRow({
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

function ViolationRow({
  violation,
  canReadSql,
}: {
  violation: ViolationItem;
  canReadSql: boolean;
}) {
  const location =
    violation.line_no !== null
      ? `L${violation.line_no}${violation.line_pos !== null ? `:${violation.line_pos}` : ''}`
      : EMPTY;

  return (
    <li className="border-b border-line px-2.5 py-2 last:border-b-0">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge severity={toSeverityCode(violation.severity_level)} size="sm">
          {severityLabel(violation.severity_level)}
        </Badge>
        <span className="mono text-[10.5px] text-ink">{violation.rule_code}</span>
        {violation.rule_name && (
          <span className="min-w-0 truncate text-[10px] text-muted" title={violation.rule_name}>
            {violation.rule_name}
          </span>
        )}
        <span className="mono ml-auto text-[9.5px] text-faint">{location}</span>
      </div>

      <div className="mt-1 flex flex-wrap items-center gap-1">
        {violation.is_appealed && (
          <Badge tone="accent" size="sm">
            {zh.severity.appealed}
          </Badge>
        )}
        {violation.fixable && (
          <Badge tone="neutral" size="sm">
            fixable
          </Badge>
        )}
        {!violation.severity_level && (
          <Badge severity="UNKNOWN" size="sm">
            unmapped
          </Badge>
        )}
      </div>

      {violation.description && (
        <p className="mt-1 text-[10.5px] leading-relaxed text-muted">{violation.description}</p>
      )}

      <div className="mt-1.5">
        <MaskedField
          value={violation.sql_line}
          masked={!canReadSql || Boolean(violation.masked)}
          compact
          label="SQL"
        />
      </div>
    </li>
  );
}
