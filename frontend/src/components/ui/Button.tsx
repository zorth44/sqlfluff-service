import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/cn';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'subtle';
export type ButtonSize = 'sm' | 'md' | 'lg' | 'icon';

const VARIANTS: Record<ButtonVariant, string> = {
  primary:
    'border-transparent bg-accent text-[var(--on-accent)] hover:bg-accent-strong active:bg-accent',
  secondary:
    'border-line-strong bg-panel text-ink hover:bg-panel2 hover:border-[color-mix(in_srgb,var(--line-strong)_72%,var(--text-muted))]',
  ghost: 'border-transparent bg-transparent text-muted hover:bg-panel2 hover:text-ink',
  danger:
    'border-transparent bg-[var(--danger-solid)] text-[var(--on-danger)] hover:bg-[var(--danger-solid-hover)]',
  subtle: 'border-transparent bg-accent-soft text-accent-ink hover:bg-[color-mix(in_srgb,var(--accent)_22%,transparent)]',
};

const SIZES: Record<ButtonSize, string> = {
  sm: 'h-6 px-2 text-[11px] gap-1',
  md: 'h-[30px] px-3 text-[12px] gap-1.5',
  lg: 'h-9 px-4 text-[13px] gap-2',
  icon: 'h-[30px] w-[30px] p-0 gap-0',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leadingIcon?: ReactNode;
  trailingIcon?: ReactNode;
  fullWidth?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'secondary',
    size = 'md',
    loading = false,
    leadingIcon,
    trailingIcon,
    fullWidth = false,
    className,
    children,
    disabled,
    type = 'button',
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        'inline-flex select-none items-center justify-center whitespace-nowrap rounded-[4px] border font-medium leading-none tracking-[-0.005em] transition-colors duration-[140ms] disabled:pointer-events-none disabled:opacity-50',
        VARIANTS[variant],
        SIZES[size],
        fullWidth && 'w-full',
        className,
      )}
      {...rest}
    >
      {loading ? (
        <Loader2 size={13} strokeWidth={2} className="animate-[ops-spin_0.9s_linear_infinite]" />
      ) : (
        leadingIcon
      )}
      {children}
      {!loading && trailingIcon}
    </button>
  );
});
