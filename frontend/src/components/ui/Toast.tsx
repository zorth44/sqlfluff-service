import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
  XOctagon,
} from 'lucide-react';
import { zh } from '@/i18n/zh-CN';

export type ToastVariant = 'success' | 'error' | 'warning' | 'info';

export interface ToastAction {
  label: string;
  onClick?: () => void;
  href?: string;
}

export interface ToastOptions {
  title: ReactNode;
  description?: ReactNode;
  variant?: ToastVariant;
  durationMs?: number;
  action?: ToastAction;
}

interface ActiveToast extends ToastOptions {
  id: string;
  variant: ToastVariant;
}

export interface ToastContextValue {
  toast: (options: ToastOptions) => string;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);
let toastSequence = 0;

const DEFAULT_DURATION: Record<ToastVariant, number> = {
  success: 4_000,
  error: 8_000,
  warning: 6_000,
  info: 5_000,
};

const ICONS = {
  success: CheckCircle2,
  error: XOctagon,
  warning: AlertTriangle,
  info: Info,
} as const;

const COLORS: Record<ToastVariant, string> = {
  success: 'var(--ok)',
  error: 'var(--danger)',
  warning: 'var(--warn)',
  info: 'var(--accent)',
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ActiveToast[]>([]);

  const dismiss = useCallback((id: string) => {
    setToasts((previous) => previous.filter((toast) => toast.id !== id));
  }, []);

  const toast = useCallback((options: ToastOptions) => {
    const id = `toast-${Date.now()}-${++toastSequence}`;
    const variant = options.variant ?? 'info';
    setToasts((previous) => {
      const next = [...previous, { ...options, variant, id }];
      return next.slice(-5);
    });
    return id;
  }, []);

  const value = useMemo<ToastContextValue>(() => ({ toast, dismiss }), [toast, dismiss]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      {typeof document !== 'undefined' &&
        createPortal(
          <div
            aria-live="polite"
            aria-relevant="additions"
            aria-atomic="false"
            className="pointer-events-none fixed inset-x-0 bottom-0 z-[110] flex justify-end p-4 sm:p-5"
          >
            <div className="flex w-[min(360px,100%)] flex-col gap-2">
              {toasts.map((item) => (
                <ToastItem key={item.id} toast={item} onDismiss={dismiss} />
              ))}
            </div>
          </div>,
          document.body,
        )}
    </ToastContext.Provider>
  );
}

function ToastItem({
  toast,
  onDismiss,
}: {
  toast: ActiveToast;
  onDismiss: (id: string) => void;
}) {
  const duration = toast.durationMs ?? DEFAULT_DURATION[toast.variant];
  const Icon = ICONS[toast.variant];

  useEffect(() => {
    const timer = window.setTimeout(() => onDismiss(toast.id), duration);
    return () => window.clearTimeout(timer);
  }, [duration, onDismiss, toast.id]);

  const runAction = () => {
    toast.action?.onClick?.();
    onDismiss(toast.id);
  };

  return (
    <div
      role={toast.variant === 'error' ? 'alert' : 'status'}
      className="toast-surface pointer-events-auto relative flex animate-[ops-toast-in_var(--dur)_var(--ease)] gap-2.5 overflow-hidden py-3 pl-3.5 pr-2.5"
    >
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-0 w-[2px]"
        style={{ backgroundColor: COLORS[toast.variant] }}
      />
      <Icon
        size={15}
        strokeWidth={1.8}
        aria-hidden="true"
        className="mt-0.5 shrink-0"
        style={{ color: COLORS[toast.variant] }}
      />
      <div className="min-w-0 flex-1 pr-1">
        <div className="text-[12px] font-medium leading-snug text-ink">{toast.title}</div>
        {toast.description && (
          <div className="mt-1 text-[11.5px] leading-relaxed text-muted">{toast.description}</div>
        )}
        {toast.action &&
          (toast.action.href ? (
            <a
              href={toast.action.href}
              className="mt-2 inline-flex text-[11px] font-medium text-accent-ink underline-offset-2 hover:underline"
            >
              {toast.action.label}
            </a>
          ) : (
            <button
              type="button"
              onClick={runAction}
              className="mt-2 inline-flex text-[11px] font-medium text-accent-ink underline-offset-2 hover:underline"
            >
              {toast.action.label}
            </button>
          ))}
      </div>
      <button
        type="button"
        onClick={() => onDismiss(toast.id)}
        aria-label={zh.common.dismiss}
        className="mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-[3px] text-faint transition-colors hover:bg-panel2 hover:text-ink"
      >
        <X size={12} strokeWidth={2} />
      </button>
    </div>
  );
}

export function useToast(): ToastContextValue {
  const context = useContext(ToastContext);
  if (!context) throw new Error('useToast must be used inside ToastProvider');
  return context;
}
