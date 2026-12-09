import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';
import { formatInteger } from '@/lib/format';
import {
  nonZeroSeverityRows,
  severityRows,
  severityTotal,
  type SeverityValues,
} from '@/lib/severity';

export type SeverityLegend = 'none' | 'compact' | 'full';

export interface SeverityBarProps {
  counts: SeverityValues | null | undefined;
  /** Bar thickness in pixels (default 5). */
  height?: number;
  legend?: SeverityLegend;
  showLegend?: boolean;
  emptyLabel?: string;
  className?: string;
  ariaLabel?: string;
}

/**
 * Stacked severity bar in canonical order (BLOCKER → … → UNKNOWN last).
 * UNKNOWN always carries the diagonal hatch; legend shows Chinese + English code.
 */
export function SeverityBar({
  counts,
  height = 5,
  legend = 'none',
  showLegend,
  emptyLabel = zh.data.noViolations,
  className,
  ariaLabel,
}: SeverityBarProps) {
  const allRows = severityRows(counts);
  const visibleRows = nonZeroSeverityRows(counts);
  const total = severityTotal(counts);
  const effectiveLegend: SeverityLegend = showLegend ? 'full' : legend;

  const accessibleLabel =
    ariaLabel ??
    (total === 0
      ? `${zh.data.severityBreakdown}: ${emptyLabel}`
      : `${zh.data.severityBreakdown}: ${visibleRows
          .map((row) => `${row.label} ${row.code} ${row.value}`)
          .join(' · ')}`);

  return (
    <div className={cn('min-w-0', className)}>
      <div
        role="img"
        aria-label={accessibleLabel}
        className="relative w-full overflow-hidden rounded-[2px] bg-[var(--track)]"
        style={{ height }}
      >
        <div className="flex h-full w-full">
          {visibleRows.map((row) => (
            <span
              key={row.code}
              title={`${row.label} ${row.code} · ${formatInteger(row.value)}`}
              className={cn('h-full shrink-0', row.hatched && 'hatch')}
              style={{
                width: `${(row.value / total) * 100}%`,
                minWidth: 2,
                backgroundColor: row.color,
              }}
            />
          ))}
        </div>
      </div>

      {effectiveLegend !== 'none' && (
        <div
          className={cn(
            'mt-2 flex flex-wrap items-center gap-x-3.5 gap-y-1',
            effectiveLegend === 'compact' && 'gap-x-3',
          )}
        >
          {(effectiveLegend === 'full' ? allRows : allRows.filter((row) => row.value > 0)).map(
            (row) => (
              <span
                key={row.code}
                className="inline-flex items-center gap-1.5 text-[10px] leading-none"
                title={`${row.label} · ${row.code}`}
              >
                <span
                  aria-hidden="true"
                  className={cn('size-[7px] rounded-[1.5px]', row.hatched && 'hatch')}
                  style={{ backgroundColor: row.color }}
                />
                <span className="text-muted">{row.label}</span>
                <span className="mono text-[10px] tracking-[0.02em] text-faint">{row.code}</span>
                <span className="tnum text-[10px] text-ink">{formatInteger(row.value)}</span>
              </span>
            ),
          )}
        </div>
      )}
    </div>
  );
}
