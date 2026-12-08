import { forwardRef, useId, type InputHTMLAttributes, type ReactNode } from 'react';
import { cn } from '@/lib/cn';

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'size'> {
  label?: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  leading?: ReactNode;
  trailing?: ReactNode;
  mono?: boolean;
  containerClassName?: string;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    label,
    hint,
    error,
    leading,
    trailing,
    mono = false,
    containerClassName,
    className,
    placeholder,
    id,
    required,
    'aria-label': ariaLabel,
    ...rest
  },
  ref,
) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const describedBy = error || hint ? `${inputId}-desc` : undefined;

  return (
    <div className={containerClassName}>
      {label && (
        <label
          htmlFor={inputId}
          className="mb-1.5 flex items-center justify-between gap-2 text-[11px] font-medium text-muted"
        >
          <span>
            {label}
            {required && <span className="ml-1 text-danger-ink">*</span>}
          </span>
        </label>
      )}
      <div className="relative">
        {leading && (
          <span className="pointer-events-none absolute inset-y-0 left-0 flex w-8 items-center justify-center text-faint">
            {leading}
          </span>
        )}
        <input
          ref={ref}
          id={inputId}
          required={required}
          aria-label={ariaLabel ?? (label ? undefined : placeholder)}
          placeholder={placeholder}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(
            'h-[30px] w-full rounded-[4px] border bg-panel text-[12.5px] text-ink shadow-none outline-none transition-colors duration-[140ms] placeholder:text-faint',
            'border-line-strong hover:border-[color-mix(in_srgb,var(--line-strong)_70%,var(--text-faint))] focus:border-accent focus:ring-2 focus:ring-accent-soft',
            leading ? 'pl-8' : 'pl-2.5',
            trailing ? 'pr-9' : 'pr-2.5',
            mono && 'mono text-[12px]',
            error
              ? 'border-danger focus:border-danger focus:ring-[color-mix(in_srgb,var(--danger)_18%,transparent)]'
              : '',
            'disabled:cursor-not-allowed disabled:opacity-55',
            className,
          )}
          {...rest}
        />
        {trailing && <span className="absolute inset-y-0 right-1 flex items-center">{trailing}</span>}
      </div>
      {error ? (
        <p id={`${inputId}-desc`} role="alert" className="mt-1.5 text-[10.5px] text-danger-ink">
          {error}
        </p>
      ) : hint ? (
        <p id={`${inputId}-desc`} className="mt-1.5 text-[10.5px] text-faint">
          {hint}
        </p>
      ) : null}
    </div>
  );
});
