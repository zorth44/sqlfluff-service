import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
} from 'lucide-react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';
import { Button } from '@/components/ui/Button';

export interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  hasNext?: boolean;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (pageSize: number) => void;
  pageSizeOptions?: number[];
  disabled?: boolean;
  className?: string;
}

const DEFAULT_PAGE_SIZES = [25, 50, 100];

export function Pagination({
  page,
  pageSize,
  total,
  hasNext,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = DEFAULT_PAGE_SIZES,
  disabled = false,
  className,
}: PaginationProps) {
  const pages = Math.max(1, Math.ceil(total / Math.max(1, pageSize)));
  const current = Math.min(Math.max(1, page), pages);
  const from = total === 0 ? 0 : (current - 1) * pageSize + 1;
  const to = Math.min(current * pageSize, total);
  const canPrev = current > 1 && !disabled;
  const canNext = (hasNext ?? current < pages) && !disabled;

  return (
    <div
      className={cn(
        'flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-1 py-2.5 text-[11px] text-muted',
        className,
      )}
    >
      <div className="flex items-center gap-3">
        <span className="tnum">{zh.pagination.range(from, to, total)}</span>
        {onPageSizeChange && (
          <label className="flex items-center gap-1.5 text-faint">
            <span>{zh.pagination.rowsPerPage}</span>
            <select
              value={pageSize}
              onChange={(event) => onPageSizeChange(Number(event.target.value))}
              disabled={disabled}
              className="h-[24px] appearance-none rounded-[3px] border border-line-strong bg-panel px-1.5 pr-5 text-[11px] text-ink outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-soft"
              style={{
                backgroundImage:
                  'linear-gradient(45deg, transparent 50%, var(--text-faint) 50%), linear-gradient(135deg, var(--text-faint) 50%, transparent 50%)',
                backgroundPosition:
                  'calc(100% - 10px) 10px, calc(100% - 7px) 10px',
                backgroundSize: '3px 3px, 3px 3px',
                backgroundRepeat: 'no-repeat',
              }}
            >
              {pageSizeOptions.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <div className="flex items-center gap-1">
        <Button
          size="icon"
          variant="ghost"
          disabled={!canPrev}
          onClick={() => onPageChange(1)}
          aria-label={zh.pagination.first}
          title={zh.pagination.first}
        >
          <ChevronsLeft size={13} strokeWidth={1.8} />
        </Button>
        <Button
          size="icon"
          variant="ghost"
          disabled={!canPrev}
          onClick={() => onPageChange(current - 1)}
          aria-label={zh.pagination.previous}
          title={zh.pagination.previous}
        >
          <ChevronLeft size={13} strokeWidth={1.8} />
        </Button>
        <span className="tnum px-1.5 text-[10.5px] text-faint">
          {zh.pagination.pageOf(current, pages)}
        </span>
        <Button
          size="icon"
          variant="ghost"
          disabled={!canNext}
          onClick={() => onPageChange(current + 1)}
          aria-label={zh.pagination.next}
          title={zh.pagination.next}
        >
          <ChevronRight size={13} strokeWidth={1.8} />
        </Button>
        <Button
          size="icon"
          variant="ghost"
          disabled={!canNext}
          onClick={() => onPageChange(pages)}
          aria-label={zh.pagination.last}
          title={zh.pagination.last}
        >
          <ChevronsRight size={13} strokeWidth={1.8} />
        </Button>
        <span className="tnum ml-1 hidden text-[10.5px] text-faint sm:inline">
          {zh.pagination.total(total)}
        </span>
      </div>
    </div>
  );
}
