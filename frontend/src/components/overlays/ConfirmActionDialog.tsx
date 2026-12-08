import { useEffect, useId, useState, type ReactNode } from 'react';
import { AlertTriangle, Check, Copy, X } from 'lucide-react';
import { Dialog } from '@/components/ui/Dialog';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { copyText } from '@/lib/clipboard';

export interface ConfirmStateRow {
  label: string;
  value: ReactNode;
  mono?: boolean;
  tone?: 'default' | 'warn' | 'danger';
}

export interface ConfirmResultColumn {
  key: string;
  label: string;
}

export interface ConfirmResultTable {
  columns: ConfirmResultColumn[];
  rows: Array<Record<string, ReactNode>>;
}

export interface ConfirmActionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  liveState?: ConfirmStateRow[];
  consequences?: ReactNode[];
  confirmLabel: string;
  cancelLabel?: string;
  destructive?: boolean;
  /** When set, the operator must type this exact phrase to enable confirm. */
  typedConfirmation?: string | null;
  isPending?: boolean;
  error?: ReactNode;
  result?: ConfirmResultTable | null;
  operationId?: string | null;
  onConfirm: () => void;
  children?: ReactNode;
}

/**
 * Confirmation surface with live state, consequences, optional typed
 * confirmation for large batches, operation id, and a per-task result table.
 * Destructive actions are never optimistic; results replace the footer CTA.
 */
export function ConfirmActionDialog({
  open,
  onOpenChange,
  title,
  description,
  liveState = [],
  consequences = [],
  confirmLabel,
  cancelLabel = zh.common.cancel,
  destructive = false,
  typedConfirmation = null,
  isPending = false,
  error,
  result = null,
  operationId,
  onConfirm,
  children,
}: ConfirmActionDialogProps) {
  const baseId = useId();
  const titleId = `${baseId}-title`;
  const descriptionId = `${baseId}-desc`;
  const [typed, setTyped] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (open) {
      setTyped('');
      setCopied(false);
    }
  }, [open]);

  const mismatch = Boolean(typedConfirmation) && typed !== typedConfirmation;
  const confirmDisabled = isPending || mismatch;

  const copyOperationId = async () => {
    if (!operationId) return;
    const ok = await copyText(operationId);
    if (!ok) return;
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1_400);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      labelledBy={titleId}
      describedBy={description ? descriptionId : undefined}
      closeOnScrim={!isPending}
      closeOnEscape={!isPending}
      className="max-w-[560px]"
    >
      <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div className="flex min-w-0 items-start gap-3">
          <span
            aria-hidden="true"
            className={cn(
              'mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-[5px] border',
              result
                ? 'border-[color-mix(in_srgb,var(--ok)_32%,transparent)] bg-ok-soft text-ok-ink'
                : destructive
                  ? 'border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft text-danger-ink'
                  : 'border-[color-mix(in_srgb,var(--warn)_32%,transparent)] bg-warn-soft text-warn-ink',
            )}
          >
            {result ? <Check size={15} strokeWidth={2} /> : <AlertTriangle size={15} strokeWidth={1.9} />}
          </span>
          <div className="min-w-0">
            <div className="eyebrow">{zh.overlay.confirm}</div>
            <h2
              id={titleId}
              className="mt-1 text-[14px] font-semibold leading-snug tracking-[-0.01em] text-ink"
            >
              {title}
            </h2>
            {description && (
              <p id={descriptionId} className="mt-1 text-[11.5px] leading-relaxed text-muted">
                {description}
              </p>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={() => onOpenChange(false)}
          disabled={isPending}
          aria-label={zh.common.close}
          title={zh.common.close}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-[3px] text-faint transition-colors hover:bg-panel2 hover:text-ink disabled:pointer-events-none disabled:opacity-40"
        >
          <X size={14} strokeWidth={1.8} />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {liveState.length > 0 && (
          <section>
            <div className="eyebrow mb-1.5">{zh.overlay.confirmAction.liveState}</div>
            <dl className="panel-inset px-3 py-1">
              {liveState.map((row) => (
                <div
                  key={row.label}
                  className="flex items-baseline justify-between gap-4 border-b border-line py-1.5 last:border-b-0"
                >
                  <dt className="shrink-0 text-[10px] text-faint">{row.label}</dt>
                  <dd
                    className={cn(
                      'min-w-0 truncate text-right text-[10.5px]',
                      row.mono && 'mono',
                      row.tone === 'danger'
                        ? 'text-danger-ink'
                        : row.tone === 'warn'
                          ? 'text-warn-ink'
                          : 'text-muted',
                    )}
                    title={typeof row.value === 'string' ? row.value : undefined}
                  >
                    {row.value}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        )}

        {consequences.length > 0 && (
          <section>
            <div className="eyebrow mb-1.5">{zh.overlay.confirmAction.consequences}</div>
            <ul className="space-y-1.5">
              {consequences.map((consequence, index) => (
                <li
                  key={index}
                  className="flex gap-2 text-[11px] leading-relaxed text-muted"
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      'mt-[6px] size-1 shrink-0 rounded-[1px]',
                      destructive ? 'bg-danger' : 'bg-warn',
                    )}
                  />
                  <span>{consequence}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {children}

        {typedConfirmation && (
          <section>
            <div className="mb-1.5 text-[11px] text-muted">
              {zh.overlay.confirmAction.typeToConfirm}
            </div>
            <div className="mono mb-2 inline-flex rounded-[3px] border border-line bg-panel2 px-1.5 py-0.5 text-[10.5px] text-ink">
              {typedConfirmation}
            </div>
            <Input
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
              placeholder={zh.overlay.confirmAction.typePlaceholder}
              aria-label={zh.overlay.confirmAction.typeToConfirm}
              mono
              autoComplete="off"
              spellCheck={false}
              data-autofocus
              aria-invalid={mismatch || undefined}
              error={
                typed.length > 0 && mismatch ? zh.overlay.confirmAction.typingMismatch : undefined
              }
            />
          </section>
        )}

        {operationId && (
          <div className="flex items-center justify-between gap-2 rounded-[4px] border border-line bg-[color-mix(in_srgb,var(--panel-2)_45%,transparent)] px-2.5 py-1.5">
            <span className="shrink-0 text-[10px] text-faint">{zh.common.operationId}</span>
            <span className="mono min-w-0 truncate text-[10px] text-muted" title={operationId}>
              {operationId}
            </span>
            <button
              type="button"
              onClick={() => void copyOperationId()}
              aria-label={copied ? zh.common.copied : zh.common.copy}
              title={copied ? zh.common.copied : zh.common.copy}
              className="inline-flex size-5 shrink-0 items-center justify-center rounded-[2px] text-faint hover:bg-panel2 hover:text-ink"
            >
              {copied ? <Check size={10} /> : <Copy size={10} />}
            </button>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="rounded-[4px] border border-[color-mix(in_srgb,var(--danger)_32%,transparent)] bg-danger-soft px-2.5 py-2 text-[11px] leading-relaxed text-danger-ink"
          >
            {error}
          </div>
        )}

        {result && (
          <section>
            <div className="eyebrow mb-1.5">{zh.overlay.confirmAction.resultTitle}</div>
            <div className="panel-inset max-h-56 overflow-auto">
              <table className="data-table">
                <thead>
                  <tr>
                    {result.columns.map((column) => (
                      <th key={column.key}>{column.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.rows.map((row, index) => (
                    <tr key={index}>
                      {result.columns.map((column) => (
                        <td key={column.key}>{row[column.key]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-line bg-[color-mix(in_srgb,var(--panel-2)_35%,transparent)] px-5 py-3">
        <span className="max-w-[30ch] text-[10px] leading-snug text-faint">
          {zh.overlay.confirmAction.operationNote}
        </span>
        <div className="flex items-center gap-2">
          {result ? (
            <Button variant="secondary" onClick={() => onOpenChange(false)}>
              {zh.common.close}
            </Button>
          ) : (
            <>
              <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={isPending}>
                {cancelLabel}
              </Button>
              <Button
                variant={destructive ? 'danger' : 'primary'}
                onClick={onConfirm}
                loading={isPending}
                disabled={confirmDisabled}
              >
                {isPending ? zh.overlay.confirmAction.pending : confirmLabel}
              </Button>
            </>
          )}
        </div>
      </div>
    </Dialog>
  );
}
