import { forwardRef, useId, type ReactNode, type SelectHTMLAttributes } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> {
  label?: ReactNode;
  hint?: ReactNode;
  error?: ReactNode;
  options?: SelectOption[];
  placeholder?: string;
  containerClassName?: string;
  mono?: boolean;
}

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  {
    label,
    hint,
    error,
    options,
    placeholder,
    containerClassName,
    className,
    id,
    mono = false,
    children,
    'aria-label': ariaLabel,
    ...rest
  },
  ref,
) {
  const generatedId = useId();
  const selectId = id ?? generatedId;
  const describedBy = error || hint ? `${selectId}-desc` : undefined;

  return (
    <div className={containerClassName}>
      {label && (
        <label
          htmlFor={selectId}
          className="mb-1.5 block text-[11px] font-medium text-muted"
        >
          {label}
        </label>
      )}
      <div className="relative">
        <select
          ref={ref}
          id={selectId}
          aria-label={ariaLabel ?? (label ? undefined : placeholder)}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={cn(
            'h-[30px] w-full appearance-none rounded-[4px] border border-line-strong bg-panel pl-2.5 pr-7 text-[12px] text-ink outline-none transition-colors duration-[140ms]',
            'hover:border-[color-mix(in_srgb,var(--line-strong)_70%,var(--text-faint))] focus:border-accent focus:ring-2 focus:ring-accent-soft',
            mono && 'mono text-[11.5px]',
            error ? 'border-danger' : '',
            'disabled:cursor-not-allowed disabled:opacity-55',
            className,
          )}
          {...rest}
        >
          {placeholder && <option value="">{placeholder}</option>}
          {options
            ? options.map((option) => (
                <option key={option.value} value={option.value} disabled={option.disabled}>
                  {option.label}
                </option>
              ))
            : children}
        </select>
        <ChevronDown
          size={13}
          strokeWidth={1.8}
          aria-hidden="true"
          className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-faint"
        />
      </div>
      {error ? (
        <p id={`${selectId}-desc`} role="alert" className="mt-1.5 text-[10.5px] text-danger-ink">
          {error}
        </p>
      ) : hint ? (
        <p id={`${selectId}-desc`} className="mt-1.5 text-[10.5px] text-faint">
          {hint}
        </p>
      ) : null}
    </div>
  );
});
