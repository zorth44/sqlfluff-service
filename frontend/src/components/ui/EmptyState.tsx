import type { ReactNode } from 'react';
import { Inbox } from 'lucide-react';
import { cn } from '@/lib/cn';
import { zh } from '@/i18n/zh-CN';

export interface EmptyStateProps {
  title?: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
  className?: string;
}

export function EmptyState({
  title = zh.common.noData,
  description,
  icon,
  action,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center px-6 text-center',
        compact ? 'py-8' : 'py-14',
        className,
      )}
    >
      <div className="relative mb-4 flex size-9 items-center justify-center rounded-[5px] border border-line bg-panel2 text-faint">
        <span className="absolute -left-px -top-px size-1.5 border-l border-t border-line-strong" />
        <span className="absolute -bottom-px -right-px size-1.5 border-b border-r border-line-strong" />
        {icon ?? <Inbox size={15} strokeWidth={1.6} />}
      </div>
      <p className="text-[13px] font-medium text-ink">{title}</p>
      {description && (
        <p className="mt-1.5 max-w-[52ch] text-[11.5px] leading-relaxed text-muted">{description}</p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
