import { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, CloudOff, Menu, Search } from 'lucide-react';
import { useLivePause, useMeta, usePulseOverview } from '@/api/queries';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDurationSec, formatInteger } from '@/lib/format';
import { severityCss } from '@/lib/severity';
import type { AlertItem, AlertSeverity, InstanceStatus } from '@/api/types';

const INSTANCE_COLOR: Record<InstanceStatus, string> = {
  healthy: 'var(--ok)',
  warning: 'var(--warn)',
  unhealthy: 'var(--danger)',
  unreachable: 'var(--text-faint)',
};

const ALERT_WEIGHT: Record<string, number> = {
  BLOCKER: 0,
  CRITICAL: 1,
  warn: 2,
  MAJOR: 2,
  MINOR: 3,
  INFO: 4,
  info: 4,
  ok: 5,
  UNKNOWN: 6,
};

function alertWeight(severity: AlertSeverity): number {
  return ALERT_WEIGHT[severity] ?? 9;
}

function alertColor(severity: AlertSeverity): string {
  if (severity === 'warn') return 'var(--warn)';
  if (severity === 'ok') return 'var(--ok)';
  if (severity === 'info') return 'var(--sev-info)';
  return severityCss(severity);
}

function pickWorstAlert(alerts: AlertItem[]): AlertItem | null {
  return alerts.reduce<AlertItem | null>((worst, alert) => {
    if (!worst) return alert;
    return alertWeight(alert.severity) < alertWeight(worst.severity) ? alert : worst;
  }, null);
}

export interface StatusRibbonProps {
  onOpenPalette: () => void;
  onOpenNav: () => void;
}

/**
 * 44px sticky telemetry ribbon. Reads `/pulse/overview` at T0 (10 s) and the
 * cached `/meta` payload from auth. Every segment is a navigation affordance.
 */
export function StatusRibbon({ onOpenPalette, onOpenNav }: StatusRibbonProps) {
  const navigate = useNavigate();
  const auth = useAuth();
  const { paused, togglePaused } = useLivePause();
  const metaQuery = useMeta();
  const { data, isLoading, isError } = usePulseOverview();

  const notConfigured = (metaQuery.data ?? auth.meta)?.source_configured === false;
  const queue = data?.queue;
  const workers = data?.workers;
  const instances = data?.instances ?? [];
  // A fresh container has no source yet: keep the ribbon calm and let the
  // onboarding bar own that message instead of flagging “数据源不可用”.
  const alerts = useMemo(
    () =>
      (data?.alerts ?? []).filter(
        (alert) => !(notConfigured && alert.id === 'source_degraded'),
      ),
    [data?.alerts, notConfigured],
  );
  const worstAlert = useMemo(() => pickWorstAlert(alerts), [alerts]);
  const offline = isError && !notConfigured;
  const isMac =
    typeof navigator !== 'undefined' && /mac|iphone|ipad/i.test(navigator.platform || '');
  const paletteShortcut = isMac ? '⌘K' : 'Ctrl K';

  const openAlert = (alert: AlertItem) => {
    if (alert.href && alert.href.startsWith('/')) {
      navigate(alert.href);
      return;
    }
    navigate('/trust/integrity');
  };

  return (
    <div
      aria-live="polite"
      aria-atomic="false"
      aria-label={zh.a11y.statusRibbon}
      className="ribbon sticky top-0 z-30 h-11"
    >
      <div className="flex h-full min-w-0 items-center overflow-hidden">
        <button
          type="button"
          onClick={onOpenNav}
          data-ops-nav-toggle
          aria-label={zh.a11y.mainNavigation}
          className="flex h-full w-11 shrink-0 items-center justify-center border-r border-line text-muted hover:bg-panel2 hover:text-ink lg:hidden"
        >
          <Menu size={15} strokeWidth={1.8} />
        </button>

        <div className="hidden h-full shrink-0 items-center gap-2 border-r border-line px-3 md:flex">
          <span className="eyebrow hidden xl:inline">{zh.ribbon.instances}</span>
          <div className="flex items-center gap-1.5">
            {instances.slice(0, 4).map((instance) => {
              const color = INSTANCE_COLOR[instance.overall_status];
              const hollow = instance.overall_status === 'unreachable';
              return (
                <button
                  key={instance.target_id}
                  type="button"
                  onClick={() => navigate('/instances')}
                  title={`${instance.name} · ${zh.instanceStatus[instance.overall_status]}`}
                  aria-label={`${instance.name} · ${zh.instanceStatus[instance.overall_status]}`}
                  className="inline-flex size-4 items-center justify-center rounded-full transition-colors duration-[140ms] hover:bg-panel2"
                >
                  <span
                    className="size-[6px] rounded-full"
                    style={
                      hollow
                        ? { border: `1px solid ${color}`, backgroundColor: 'transparent' }
                        : {
                            backgroundColor: color,
                            boxShadow: `0 0 0 2px color-mix(in srgb, ${color} 16%, transparent)`,
                          }
                    }
                  />
                </button>
              );
            })}
            {instances.length === 0 && (
              <span className="mono text-[10px] text-faint">{isLoading ? '…' : '—'}</span>
            )}
            {instances.length > 4 && (
              <span className="mono text-[10px] text-faint">+{instances.length - 4}</span>
            )}
          </div>
        </div>

        <button
          type="button"
          onClick={() => navigate('/queue?lane=claimable')}
          title={zh.ribbon.navigateQueue}
          className="ribbon-segment"
        >
          <span className="text-[10px] text-faint">{zh.ribbon.claimable}</span>
          <span className="tnum text-[12px] font-medium text-accent-ink">
            {formatInteger(queue?.claimable)}
          </span>
        </button>

        <button
          type="button"
          onClick={() => navigate('/queue?lane=claimable')}
          title={zh.ribbon.oldestPending}
          className="ribbon-segment hidden sm:inline-flex"
        >
          <span className="text-[10px] text-faint">{zh.ribbon.oldestPending}</span>
          <span
            className={cn(
              'tnum text-[11.5px]',
              (queue?.oldest_pending_age_s ?? 0) > 900 ? 'text-warn-ink' : 'text-ink',
            )}
          >
            {formatDurationSec(queue?.oldest_pending_age_s)}
          </span>
        </button>

        <button
          type="button"
          onClick={() => navigate('/queue#workers')}
          title={zh.ribbon.navigateWorkers}
          className="ribbon-segment hidden md:inline-flex"
        >
          <span className="text-[10px] text-faint">{zh.ribbon.workers}</span>
          <WorkerCount color="var(--ok)" value={workers?.active} label={zh.ribbon.active} />
          <WorkerCount color="var(--warn)" value={workers?.silent} label={zh.ribbon.silent} />
          <WorkerCount color="var(--danger)" value={workers?.dead} label={zh.ribbon.dead} />
        </button>

        {worstAlert ? (
          <button
            type="button"
            onClick={() => openAlert(worstAlert)}
            title={worstAlert.detail ?? worstAlert.title}
            className="ribbon-segment hidden min-w-0 max-w-[280px] xl:inline-flex"
          >
            <AlertTriangle
              size={11}
              strokeWidth={1.9}
              className="shrink-0"
              style={{ color: alertColor(worstAlert.severity) }}
            />
            <span className="truncate text-[11px] text-muted">{worstAlert.title}</span>
            {alerts.length > 1 && (
              <span className="mono shrink-0 text-[10px] text-faint">+{alerts.length - 1}</span>
            )}
          </button>
        ) : (
          <div className="ribbon-segment hidden xl:inline-flex">
            <span className="text-[10px] text-faint">{zh.ribbon.noAlerts}</span>
          </div>
        )}

        <div className="min-w-0 flex-1" />

        {offline && (
          <span
            className="hidden shrink-0 items-center gap-1.5 px-2 text-[10px] text-danger-ink md:flex"
            title={zh.ribbon.offline}
          >
            <CloudOff size={11} strokeWidth={1.9} />
            <span className="hidden 2xl:inline">{zh.ribbon.offline}</span>
          </span>
        )}

        {data?.degraded && !offline && !notConfigured && (
          <span className="hidden shrink-0 items-center gap-1.5 px-2 text-[10px] text-warn-ink 2xl:flex">
            <AlertTriangle size={11} strokeWidth={1.9} />
            {zh.ribbon.degraded}
          </span>
        )}

        <div className="flex h-full shrink-0 items-center gap-2 border-l border-line px-2">
          {auth.isDemo && (
            <span
              title={zh.app.demo}
              className="mono hidden rounded-[2px] border border-[color-mix(in_srgb,var(--warn)_30%,transparent)] px-1 py-0.5 text-[10px] tracking-[0.12em] text-warn-ink xl:inline"
            >
              {zh.app.demoCode}
            </span>
          )}

          <button
            type="button"
            onClick={togglePaused}
            aria-pressed={!paused}
            title={paused ? zh.ribbon.resumeLive : zh.ribbon.pauseLive}
            className={cn(
              'inline-flex h-6 items-center gap-1.5 rounded-[3px] border px-1.5 text-[10px] font-medium tracking-[0.08em] transition-colors duration-[140ms]',
              paused
                ? 'border-line-strong bg-panel2 text-faint hover:text-muted'
                : 'border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft text-ok-ink',
            )}
          >
            <span className="live-dot" data-paused={paused} aria-hidden="true" />
            {paused ? zh.ribbon.paused : zh.ribbon.live}
          </button>

          <button
            type="button"
            onClick={onOpenPalette}
            title={zh.ribbon.openPalette}
            aria-label={`${zh.ribbon.openPalette} · ${paletteShortcut}`}
            className="inline-flex h-6 items-center gap-1.5 rounded-[4px] border border-line bg-panel2 px-1.5 text-faint transition-colors duration-[140ms] hover:border-line-strong hover:text-ink"
          >
            <Search size={11} strokeWidth={1.9} />
            <span className="mono text-[10px] tracking-[0.02em]">{paletteShortcut}</span>
          </button>
        </div>
      </div>
    </div>
  );
}

function WorkerCount({
  color,
  value,
  label,
}: {
  color: string;
  value: number | undefined;
  label: string;
}) {
  return (
    <span className="inline-flex items-center gap-1" title={label}>
      <span className="size-[5px] rounded-full" style={{ backgroundColor: color }} aria-hidden="true" />
      <span className="tnum text-[11.5px] text-ink">{formatInteger(value)}</span>
      <span className="sr-only">{label}</span>
    </span>
  );
}
