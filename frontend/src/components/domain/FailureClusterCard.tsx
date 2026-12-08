import { RotateCcw } from 'lucide-react';
import type { FailureClass } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';

export interface FailureCluster {
  failure_class: FailureClass | string | null;
  count: number;
  message: string;
  affected_products: string[];
  sample_task_ids: string[];
}

export interface FailureClusterCardProps {
  cluster: FailureCluster;
  canRetry?: boolean;
  selected?: boolean;
  onSelect?: (selected: boolean) => void;
  onRetry?: () => void;
  /** Number of currently selected tasks to retry; defaults to the cluster count. */
  retryCount?: number;
  className?: string;
}

const TONE: Record<string, BadgeTone> = {
  PERMANENT: 'danger',
  LEASE_LOST: 'warn',
  TIMEOUT: 'warn',
  CANCELLED: 'muted',
  SKIPPED_INVALID_SQL: 'muted',
  INFRA: 'danger',
  UNKNOWN: 'neutral',
};

export function FailureClusterCard({
  cluster,
  canRetry = false,
  selected = false,
  onSelect,
  onRetry,
  retryCount,
  className,
}: FailureClusterCardProps) {
  const code = cluster.failure_class ?? 'UNKNOWN';
  const label = zh.failureClass[code as keyof typeof zh.failureClass] ?? zh.failureClass.UNKNOWN;
  const count = retryCount ?? cluster.count;

  return (
    <Card
      className={cn(
        'transition-colors duration-[140ms]',
        selected && 'border-[color-mix(in_srgb,var(--accent)_45%,var(--line))]',
        className,
      )}
    >
      <div className="p-3.5">
        <div className="flex items-start gap-2.5">
          {onSelect && (
            <input
              type="checkbox"
              checked={selected}
              onChange={(event) => onSelect(event.target.checked)}
              aria-label={`${selected ? zh.common.selected : zh.common.clear}: ${label} ${code}`}
              className="mt-0.5 size-3.5 shrink-0 cursor-pointer accent-[var(--accent)]"
            />
          )}
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={TONE[code] ?? 'neutral'} dot>
                {label}
              </Badge>
              <span className="mono text-[10px] text-faint">{code}</span>
              <span className="tnum ml-auto text-[11px] text-muted">
                {zh.failureCluster.occurrences(cluster.count)}
              </span>
            </div>

            <p
              className="mono mt-2 line-clamp-3 rounded-[3px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_55%,transparent)] px-2 py-1.5 text-[10.5px] leading-relaxed text-muted"
              title={cluster.message}
            >
              {cluster.message || zh.failureCluster.noMessage}
            </p>

            <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
              <span className="text-[10px] text-faint">{zh.failureCluster.affectedProducts}</span>
              {cluster.affected_products.slice(0, 4).map((product) => (
                <Badge key={product} tone="neutral" size="sm">
                  {product}
                </Badge>
              ))}
              {cluster.affected_products.length > 4 && (
                <span className="mono text-[10px] text-faint">
                  +{cluster.affected_products.length - 4}
                </span>
              )}
            </div>

            {cluster.sample_task_ids.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <span className="text-[10px] text-faint">{zh.failureCluster.sampleTasks}</span>
                {cluster.sample_task_ids.slice(0, 3).map((taskId) => (
                  <span
                    key={taskId}
                    className="mono rounded-[2px] border border-line bg-panel2 px-1 py-0.5 text-[10px] text-muted"
                    title={taskId}
                  >
                    {taskId.length > 18 ? `${taskId.slice(0, 18)}…` : taskId}
                  </span>
                ))}
                {cluster.sample_task_ids.length > 3 && (
                  <span className="mono text-[10px] text-faint">
                    +{cluster.sample_task_ids.length - 3}
                  </span>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3.5 py-2.5">
        <span className="max-w-[36ch] text-[10px] leading-snug text-faint">
          {canRetry ? zh.failureCluster.retryHint : zh.failureCluster.operatorOnly}
        </span>
        <Button
          size="sm"
          variant="secondary"
          disabled={!canRetry || !onRetry}
          onClick={onRetry}
          leadingIcon={<RotateCcw size={11} strokeWidth={1.9} />}
          title={canRetry ? zh.failureCluster.retryHint : zh.failureCluster.operatorOnly}
        >
          {zh.failureCluster.retrySelected(count)}
        </Button>
      </div>
    </Card>
  );
}
