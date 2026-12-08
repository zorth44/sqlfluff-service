import {
  createContext,
  useCallback,
  useContext,
  useId,
  useState,
  type HTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { cn } from '@/lib/cn';

export type TabsVariant = 'underline' | 'segmented';

interface TabsContextValue {
  value: string;
  setValue: (value: string) => void;
  variant: TabsVariant;
  baseId: string;
}

const TabsContext = createContext<TabsContextValue | null>(null);

function useTabsContext(component: string): TabsContextValue {
  const context = useContext(TabsContext);
  if (!context) throw new Error(`${component} must be used inside Tabs`);
  return context;
}

function sanitize(value: string): string {
  return value.replace(/[^\w-]/g, '_');
}

export interface TabsProps {
  value?: string;
  defaultValue?: string;
  onValueChange?: (value: string) => void;
  variant?: TabsVariant;
  className?: string;
  children: ReactNode;
}

export function Tabs({
  value,
  defaultValue = '',
  onValueChange,
  variant = 'underline',
  className,
  children,
}: TabsProps) {
  const [uncontrolled, setUncontrolled] = useState(defaultValue);
  const baseId = useId();
  const current = value ?? uncontrolled;

  const setValue = useCallback(
    (next: string) => {
      if (value === undefined) setUncontrolled(next);
      onValueChange?.(next);
    },
    [value, onValueChange],
  );

  return (
    <TabsContext.Provider value={{ value: current, setValue, variant, baseId }}>
      <div className={className}>{children}</div>
    </TabsContext.Provider>
  );
}

export function TabsList({
  className,
  children,
  ...rest
}: HTMLAttributes<HTMLDivElement>) {
  const { variant } = useTabsContext('TabsList');
  return (
    <div
      role="tablist"
      className={cn(
        variant === 'underline'
          ? 'flex items-center gap-4 border-b border-line'
          : 'inline-flex items-center gap-0.5 rounded-[5px] border border-line bg-panel2 p-0.5',
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}

export interface TabsTriggerProps {
  value: string;
  disabled?: boolean;
  className?: string;
  children: ReactNode;
}

export function TabsTrigger({ value, disabled, className, children }: TabsTriggerProps) {
  const { value: current, setValue, variant, baseId } = useTabsContext('TabsTrigger');
  const isActive = current === value;

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    const list = event.currentTarget.closest('[role="tablist"]');
    const tabs = Array.from(
      list?.querySelectorAll<HTMLButtonElement>('[role="tab"]:not(:disabled)') ?? [],
    );
    if (tabs.length === 0) return;
    const index = tabs.indexOf(event.currentTarget);
    let nextIndex = index;
    if (event.key === 'ArrowLeft') nextIndex = (index - 1 + tabs.length) % tabs.length;
    if (event.key === 'ArrowRight') nextIndex = (index + 1) % tabs.length;
    if (event.key === 'Home') nextIndex = 0;
    if (event.key === 'End') nextIndex = tabs.length - 1;
    tabs[nextIndex]?.focus();
    tabs[nextIndex]?.click();
  };

  return (
    <button
      type="button"
      role="tab"
      id={`${baseId}-tab-${sanitize(value)}`}
      aria-selected={isActive}
      aria-controls={`${baseId}-panel-${sanitize(value)}`}
      tabIndex={isActive ? 0 : -1}
      disabled={disabled}
      onClick={() => setValue(value)}
      onKeyDown={onKeyDown}
      className={cn(
        'inline-flex select-none items-center whitespace-nowrap transition-colors duration-[140ms]',
        variant === 'underline'
          ? cn(
              'relative -mb-px h-8 border-b text-[12px]',
              isActive
                ? 'border-accent text-ink'
                : 'border-transparent text-muted hover:text-ink',
            )
          : cn(
              'h-6 rounded-[3px] px-2 text-[11px]',
              isActive
                ? 'bg-panel text-ink shadow-[0_0_0_1px_var(--line-strong)]'
                : 'text-faint hover:text-ink',
            ),
        'disabled:cursor-not-allowed disabled:opacity-50',
        className,
      )}
    >
      {children}
    </button>
  );
}

export interface TabsContentProps {
  value: string;
  className?: string;
  children: ReactNode;
  keepMounted?: boolean;
}

export function TabsContent({ value, className, children, keepMounted = true }: TabsContentProps) {
  const { value: current, baseId } = useTabsContext('TabsContent');
  const isActive = current === value;
  if (!isActive && !keepMounted) return null;
  return (
    <div
      role="tabpanel"
      id={`${baseId}-panel-${sanitize(value)}`}
      aria-labelledby={`${baseId}-tab-${sanitize(value)}`}
      hidden={!isActive}
      tabIndex={isActive ? 0 : -1}
      className={cn('focus-visible:outline-none', className)}
    >
      {children}
    </div>
  );
}
