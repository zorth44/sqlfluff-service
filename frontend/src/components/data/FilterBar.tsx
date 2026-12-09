import type { ReactNode } from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';

export interface FilterBarProps {
  children?: ReactNode;
  actions?: ReactNode;
  chips?: FilterChipSpec[];
  onClearAll?: () => void;
  sticky?: boolean;
  className?: string;
  ariaLabel?: string;
}

export interface FilterChipSpec {
  key: string;
  label: string;
  value?: string;
  onRemove?: () => void;
}

/** Sticky filter rail that sits directly under the 44px status ribbon. */
export function FilterBar({
  children,
  actions,
  chips = [],
  onClearAll,
  sticky = true,
  className,
  ariaLabel,
}: FilterBarProps) {
  return (
    <div
      role="search"
      aria-label={ariaLabel ?? zh.common.filters}
      className={cn(
        'z-20 border-b border-line bg-[color-mix(in_srgb,var(--bg)_90%,transparent)] backdrop-blur-[8px]',
        sticky && 'sticky top-11',
        className,
      )}
    >
      <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 lg:px-8">
        {children}
        {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
      </div>
      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-[color-mix(in_srgb,var(--line)_65%,transparent)] px-4 py-1.5 lg:px-8">
          <span className="eyebrow mr-1">{zh.common.activeFilters}</span>
          {chips.map((chip) => (
            <FilterChip
              key={chip.key}
              label={chip.label}
              value={chip.value}
              onRemove={chip.onRemove}
            />
          ))}
          {onClearAll && (
            <button
              type="button"
              onClick={onClearAll}
              className="ml-1 text-[10px] text-faint underline-offset-2 transition-colors hover:text-ink hover:underline"
            >
              {zh.common.clearAll}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function FilterChip({ label, value, onRemove }: FilterChipSpec) {
  return (
    <span className="inline-flex h-[22px] items-center gap-1.5 rounded-[3px] border border-line bg-panel px-1.5 text-[10.5px] text-muted">
      <span className="text-faint">{label}</span>
      {value && <span className="mono text-[10px] text-ink">{value}</span>}
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          aria-label={`${zh.common.clear} ${label}`}
          title={zh.common.clear}
          className="-mr-0.5 inline-flex size-4 items-center justify-center rounded-[2px] text-faint transition-colors hover:bg-panel2 hover:text-ink"
        >
          <X size={9} strokeWidth={2.2} />
        </button>
      )}
    </span>
  );
}
