import { AlertTriangle, ChevronDown, Database, ExternalLink, ScanSearch } from 'lucide-react';
import type { IntegrityCheck } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDurationMs, formatInteger } from '@/lib/format';
import { SEVERITY_META, toSeverityCode } from '@/lib/severity';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';

export interface IntegrityCheckCardProps {
  check: IntegrityCheck;
  onInspect?: (check: IntegrityCheck) => void;
  className?: string;
}

const CHECK_TITLES = zh.integrity.checks as unknown as Record<string, string>;

function sourceLabel(source: string): string {
  if (source === 'source') return zh.integrity.sourceSource;
  if (source === 'read_model') return zh.integrity.sourceReadModel;
  return source;
}

function renderCell(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/**
 * Integrity result card: title, severity, count, definition, index note,
 * samples table, duration, and truncation warning.
 */
export function IntegrityCheckCard({ check, onInspect, className }: IntegrityCheckCardProps) {
  const severity = toSeverityCode(check.severity);
  const meta = SEVERITY_META[severity];
  const passed = check.count === 0;
  const title = CHECK_TITLES[check.id] ?? check.title;

  const columns: string[] = [];
  for (const sample of check.samples) {
    for (const key of Object.keys(sample)) {
      if (!columns.includes(key)) columns.push(key);
    }
  }
  const visibleColumns = columns.slice(0, 5);

  return (
    <Card className={cn('relative overflow-hidden', className)}>
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-[2px]"
        style={{ backgroundColor: passed ? 'var(--ok)' : meta.color }}
      />
      <div className="p-3.5 pt-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-[12.5px] font-semibold leading-tight text-ink">{title}</h3>
            <div className="mono mt-1 text-[10px] uppercase tracking-[0.1em] text-faint">
              {check.id}
            </div>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1.5">
            {passed ? (
              <Badge tone="ok" dot>
                {zh.integrity.passed}
              </Badge>
            ) : (
              <Badge severity={severity} dot>
                {meta.label}
                <span className="mono ml-1 text-[10px]">{severity}</span>
              </Badge>
            )}
            <span className="tnum text-[20px] font-medium leading-none tracking-[-0.02em] text-ink">
              {formatInteger(check.count)}
            </span>
          </div>
        </div>

        <div className="mt-3">
          <div className="eyebrow mb-1">{zh.integrity.definition}</div>
          <code className="panel-inset mono block overflow-x-auto whitespace-pre-wrap break-words px-2 py-1.5 text-[10px] leading-relaxed text-muted">
            {check.definition}
          </code>
        </div>

        <div className="mt-2 text-[10px] leading-relaxed text-faint">
          <span className="text-muted">{zh.integrity.indexNote}</span> · {check.index_note}
        </div>

        {check.samples.length > 0 && (
          <details className="group mt-2.5 border-t border-line pt-2">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-[10px] text-muted transition-colors hover:text-ink [&::-webkit-details-marker]:hidden">
              <span className="inline-flex items-center gap-1.5">
                <ScanSearch size={10} strokeWidth={1.8} />
                {zh.integrity.samples}
                <span className="mono text-[10px] text-faint">{check.samples.length}</span>
              </span>
              <ChevronDown
                size={11}
                strokeWidth={1.8}
                className="transition-transform duration-[140ms] group-open:rotate-180"
              />
            </summary>
            <div className="mt-2 max-h-56 overflow-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    {visibleColumns.map((column) => (
                      <th key={column}>{column}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {check.samples.map((sample, index) => (
                    <tr key={index}>
                      {visibleColumns.map((column) => (
                        <td key={column}>
                          <span className="mono text-[10px]">{renderCell(sample[column])}</span>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}

        {check.truncated && (
          <div className="mt-2 flex items-start gap-1.5 rounded-[3px] border border-[color-mix(in_srgb,var(--warn)_28%,transparent)] bg-warn-soft px-2 py-1.5 text-[10px] leading-relaxed text-warn-ink">
            <AlertTriangle size={10} strokeWidth={1.9} className="mt-0.5 shrink-0" />
            {zh.integrity.truncatedHint}
          </div>
        )}

        <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-line pt-2 text-[10px] text-faint">
          <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
            <Database size={10} strokeWidth={1.8} />
            {sourceLabel(check.source)}
            <span className="text-faint" aria-hidden="true">·</span>
            {zh.integrity.duration}
            <span className="mono tnum text-muted">{formatDurationMs(check.duration_ms)}</span>
            {check.truncated && (
              <>
                <span className="text-faint" aria-hidden="true">·</span>
                <span className="text-warn-ink">{zh.integrity.truncated}</span>
              </>
            )}
          </span>
          {onInspect && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => onInspect(check)}
              leadingIcon={<ExternalLink size={10} strokeWidth={1.9} />}
            >
              {zh.common.details}
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
