import { Link } from 'react-router-dom';
import { AlertTriangle, ArrowRight, CloudOff, DatabaseZap } from 'lucide-react';
import type { ReactNode } from 'react';
import { useMeta, usePulseOverview } from '@/api/queries';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { formatDateTime } from '@/lib/time';
import { cn } from '@/lib/cn';
import { FreshnessBadge } from './FreshnessBadge';

type BannerTone = 'warn' | 'danger' | 'neutral' | 'accent';

const TONE: Record<BannerTone, string> = {
  warn: 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft text-warn-ink',
  danger: 'border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft text-danger-ink',
  neutral: 'border-line bg-panel2 text-muted',
  accent:
    'border-[color-mix(in_srgb,var(--accent)_26%,transparent)] bg-[color-mix(in_srgb,var(--accent)_8%,transparent)] text-accent-ink',
};

/**
 * Stacked system banners. A fresh container (no active datasource yet) gets a
 * calm, indigo onboarding strip; genuine source degradation keeps the amber
 * banner. There is deliberately no auth-mode warning: `auth_mode=none` is the
 * supported offline-intranet mode and must land the operator straight in the
 * console.
 */
export function DegradedBanner() {
  const auth = useAuth();
  const metaQuery = useMeta();
  const { data, isError, isLoading } = usePulseOverview();

  const meta = metaQuery.data ?? auth.meta;
  const notConfigured = meta?.source_configured === false;
  const degraded = !notConfigured && Boolean(data?.degraded);
  const offline = !notConfigured && isError && !isLoading;
  const asOfLabel = data?.as_of
    ? formatDateTime(data.as_of, { includeZone: true })
    : zh.common.unknown;

  if (!notConfigured && !degraded && !offline) return null;

  return (
    <div className="shrink-0">
      {notConfigured && (
        <Banner
          tone="accent"
          role="status"
          icon={<DatabaseZap size={13} strokeWidth={1.9} />}
          title={zh.banners.sourceNotConfiguredTitle}
          body={zh.banners.sourceNotConfiguredBody}
          action={
            <Link
              to="/settings/datasources"
              className="inline-flex h-6 items-center gap-1 rounded-[3px] border border-[color-mix(in_srgb,var(--accent)_34%,transparent)] bg-accent-soft px-2 text-[10.5px] font-medium text-accent-ink transition-colors duration-[140ms] hover:bg-[color-mix(in_srgb,var(--accent)_20%,transparent)]"
            >
              {zh.banners.sourceNotConfiguredAction}
              <ArrowRight size={10} strokeWidth={2} />
            </Link>
          }
        />
      )}
      {degraded && (
        <Banner
          tone="warn"
          role="status"
          icon={<AlertTriangle size={13} strokeWidth={1.9} />}
          title={zh.banners.degradedTitle}
          body={zh.banners.degradedBody(asOfLabel)}
          meta={data?.freshness ? <FreshnessBadge freshness={data.freshness} stale /> : null}
          action={
            <span className="inline-flex items-center gap-2">
              <Link
                to="/instances"
                className="underline decoration-current/30 underline-offset-2 hover:decoration-current"
              >
                {zh.banners.source}
              </Link>
              <Link
                to="/settings/datasources"
                className="underline decoration-current/30 underline-offset-2 hover:decoration-current"
              >
                {zh.nav.datasources}
              </Link>
            </span>
          }
        />
      )}
      {offline && !degraded && (
        <Banner
          tone="neutral"
          role="status"
          icon={<CloudOff size={13} strokeWidth={1.9} />}
          title={zh.banners.offlineTitle}
          body={zh.banners.offlineBody}
        />
      )}
    </div>
  );
}

function Banner({
  tone,
  icon,
  title,
  body,
  action,
  meta,
  role,
}: {
  tone: BannerTone;
  icon: ReactNode;
  title: string;
  body: string;
  action?: ReactNode;
  meta?: ReactNode;
  role: 'status' | 'alert';
}) {
  return (
    <div
      role={role}
      className={cn(
        'flex min-h-[30px] flex-wrap items-center gap-x-2 gap-y-1 border-b px-4 py-1.5 text-[11px]',
        TONE[tone],
      )}
    >
      <span className="shrink-0">{icon}</span>
      <span className="font-medium">{title}</span>
      <span className="text-[11px] opacity-90">— {body}</span>
      {(meta || action) && (
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {meta}
          {action}
        </span>
      )}
    </div>
  );
}
