import { Link } from 'react-router-dom';
import { AlertTriangle, CloudOff, ShieldOff } from 'lucide-react';
import type { ReactNode } from 'react';
import { usePulseOverview } from '@/api/queries';
import { useAuth } from '@/auth/AuthProvider';
import { zh } from '@/i18n/zh-CN';
import { formatDateTime } from '@/lib/time';
import { cn } from '@/lib/cn';
import { FreshnessBadge } from './FreshnessBadge';

type BannerTone = 'warn' | 'danger' | 'neutral';

const TONE: Record<BannerTone, string> = {
  warn: 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft text-warn-ink',
  danger: 'border-[color-mix(in_srgb,var(--danger)_30%,transparent)] bg-danger-soft text-danger-ink',
  neutral: 'border-line bg-panel2 text-muted',
};

/**
 * Stacked system banners: insecure auth mode (red), degraded source (amber),
 * and unreachable BFF (neutral). Renders nothing when all signals are healthy.
 */
export function DegradedBanner() {
  const auth = useAuth();
  const { data, isError, isLoading } = usePulseOverview();

  const insecure = auth.authMode === 'none' || Boolean(auth.meta?.insecure_mode);
  const degraded = Boolean(data?.degraded);
  const offline = isError && !isLoading;
  const asOfLabel = data?.as_of
    ? formatDateTime(data.as_of, { includeZone: true })
    : zh.common.unknown;

  if (!insecure && !degraded && !offline) return null;

  return (
    <div className="shrink-0">
      {insecure && (
        <Banner
          tone="danger"
          role="alert"
          icon={<ShieldOff size={13} strokeWidth={1.9} />}
          title={zh.banners.insecureTitle}
          body={zh.banners.insecureBody}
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
            <Link
              to="/instances"
              className="underline decoration-current/30 underline-offset-2 hover:decoration-current"
            >
              {zh.banners.source}
            </Link>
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
      <span>{body}</span>
      {(meta || action) && (
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {meta}
          {action}
        </span>
      )}
    </div>
  );
}
