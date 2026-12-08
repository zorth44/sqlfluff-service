import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/lib/cn';

export function Card({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn('panel', className)} {...rest}>
      {children}
    </div>
  );
}

export interface CardHeaderProps {
  title: ReactNode;
  description?: ReactNode;
  eyebrow?: ReactNode;
  actions?: ReactNode;
  className?: string;
  children?: ReactNode;
}

export function CardHeader({
  title,
  description,
  eyebrow,
  actions,
  className,
  children,
}: CardHeaderProps) {
  return (
    <div className={cn('flex items-start justify-between gap-4 px-4 pb-3 pt-4', className)}>
      <div className="min-w-0">
        {eyebrow && <div className="eyebrow mb-1.5">{eyebrow}</div>}
        <h3 className="text-[13px] font-semibold leading-tight tracking-[-0.005em] text-ink">
          {title}
        </h3>
        {description && (
          <p className="mt-1 max-w-[70ch] text-[11.5px] leading-relaxed text-muted">{description}</p>
        )}
        {children}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function CardTitle({ className, children, ...rest }: HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h3
      className={cn('text-[13px] font-semibold leading-tight tracking-[-0.005em] text-ink', className)}
      {...rest}
    >
      {children}
    </h3>
  );
}

export function CardContent({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn('px-4 pb-4', className)} {...rest}>
      {children}
    </div>
  );
}

export function CardFooter({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'flex items-center justify-between gap-3 border-t border-line px-4 py-2.5 text-[11px] text-muted',
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}
