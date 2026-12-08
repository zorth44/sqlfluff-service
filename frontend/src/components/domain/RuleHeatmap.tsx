import { useMemo } from 'react';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { SEVERITY_META, toSeverityCode } from '@/lib/severity';
import { EmptyState } from '@/components/ui/EmptyState';

export interface RuleHeatmapCell {
  file_name: string;
  hits: number;
}

export interface RuleHeatmapRule {
  rule_code: string;
  rule_name?: string | null;
  severity_level?: string | null;
  cells: RuleHeatmapCell[];
}

export interface RuleHeatmapProps {
  rules: RuleHeatmapRule[];
  /** Explicit file order. When omitted, the highest-volume files are used. */
  files?: string[];
  maxRules?: number;
  maxFiles?: number;
  onCellClick?: (ruleCode: string, fileName: string) => void;
  className?: string;
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? path;
}

/**
 * Files × top-20 rules heatmap. Intensity is hit-count normalized per dataset;
 * UNKNOWN severity cells carry the canonical hatch. Clicking a cell opens
 * violations filtered by rule and file.
 */
export function RuleHeatmap({
  rules,
  files,
  maxRules = 20,
  maxFiles = 12,
  onCellClick,
  className,
}: RuleHeatmapProps) {
  const sortedRules = useMemo(() => {
    return rules
      .map((rule) => ({
        ...rule,
        total: rule.cells.reduce((sum, cell) => sum + Math.max(0, cell.hits), 0),
      }))
      .sort((a, b) => b.total - a.total)
      .slice(0, maxRules);
  }, [rules, maxRules]);

  const fileNames = useMemo(() => {
    if (files && files.length > 0) return files.slice(0, maxFiles);
    const totals = new Map<string, number>();
    for (const rule of sortedRules) {
      for (const cell of rule.cells) {
        totals.set(cell.file_name, (totals.get(cell.file_name) ?? 0) + Math.max(0, cell.hits));
      }
    }
    return [...totals.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, maxFiles)
      .map(([fileName]) => fileName);
  }, [files, sortedRules, maxFiles]);

  const maxHits = useMemo(() => {
    let max = 0;
    for (const rule of sortedRules) {
      for (const cell of rule.cells) max = Math.max(max, cell.hits);
    }
    return Math.max(1, max);
  }, [sortedRules]);

  if (sortedRules.length === 0 || fileNames.length === 0) {
    return <EmptyState compact title={zh.heatmap.empty} className={className} />;
  }

  return (
    <div className={cn('min-w-0', className)}>
      <div className="overflow-x-auto pb-1">
        <table
          className="border-separate border-spacing-0"
          aria-label={zh.heatmap.title}
        >
          <thead>
            <tr>
              <th
                scope="col"
                className="sticky left-0 z-20 min-w-[168px] border-b border-line bg-panel px-2 py-1.5 text-left text-[10px] font-medium uppercase tracking-[0.1em] text-faint"
              >
                {zh.heatmap.rule}
              </th>
              {fileNames.map((file) => (
                <th
                  key={file}
                  scope="col"
                  title={file}
                  className="max-w-[70px] border-b border-line px-1 py-1.5 text-left text-[10px] font-normal text-faint"
                >
                  <span className="mono block max-w-[64px] truncate">{baseName(file)}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sortedRules.map((rule) => {
              const severity = toSeverityCode(rule.severity_level);
              const meta = SEVERITY_META[severity];
              const byFile = new Map(rule.cells.map((cell) => [cell.file_name, cell.hits]));
              return (
                <tr key={rule.rule_code}>
                  <th
                    scope="row"
                    className="sticky left-0 z-10 border-b border-line bg-panel px-2 py-1 text-left font-normal"
                  >
                    <div className="flex items-center gap-1.5">
                      <span
                        aria-hidden="true"
                        className={cn('size-[5px] shrink-0 rounded-full', meta.hatched && 'hatch')}
                        style={{ backgroundColor: meta.color }}
                      />
                      <span className="mono text-[10px] text-ink">{rule.rule_code}</span>
                      <span className="mono text-[10px] tracking-[0.02em] text-faint">
                        {severity}
                      </span>
                    </div>
                    {rule.rule_name && (
                      <div className="mt-0.5 max-w-[168px] truncate text-[10px] text-faint" title={rule.rule_name}>
                        {rule.rule_name}
                      </div>
                    )}
                  </th>
                  {fileNames.map((file) => {
                    const hits = byFile.get(file) ?? 0;
                    const intensity = hits === 0 ? 0 : 0.1 + (hits / maxHits) * 0.42;
                    const interactive = Boolean(onCellClick) && hits > 0;
                    return (
                      <td key={file} className="border-b border-line p-[2px]">
                        <button
                          type="button"
                          disabled={!interactive}
                          onClick={() => onCellClick?.(rule.rule_code, file)}
                          title={
                            hits === 0
                              ? `${rule.rule_code} · ${baseName(file)} · 0`
                              : zh.heatmap.cellLabel(rule.rule_code, baseName(file), hits)
                          }
                          aria-label={zh.heatmap.cellLabel(rule.rule_code, baseName(file), hits)}
                          className={cn(
                            'tnum flex h-[22px] w-full min-w-[40px] items-center justify-center rounded-[2px] text-[10px] text-ink transition-colors duration-[140ms]',
                            hits === 0 && 'cursor-default',
                            meta.hatched && hits > 0 && 'hatch',
                            interactive && 'hover:ring-1 hover:ring-[var(--line-strong)]',
                          )}
                          style={{
                            backgroundColor:
                              hits > 0
                                ? `color-mix(in srgb, ${meta.color} ${Math.round(intensity * 100)}%, transparent)`
                                : 'transparent',
                          }}
                        >
                          {hits > 0 ? (
                            hits > 99 ? '99+' : hits
                          ) : (
                            <span aria-hidden="true" className="size-[3px] rounded-full bg-line-strong" />
                          )}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="mt-2 flex items-center justify-between gap-3 text-[10px] text-faint">
        <span>{zh.heatmap.subtitle}</span>
        <span className="flex items-center gap-1.5">
          <span>{zh.heatmap.hits}</span>
          <span
            aria-hidden="true"
            className="h-[3px] w-16 rounded-full"
            style={{
              background:
                'linear-gradient(90deg, color-mix(in srgb, var(--accent) 12%, transparent), var(--accent))',
            }}
          />
        </span>
      </div>
    </div>
  );
}
