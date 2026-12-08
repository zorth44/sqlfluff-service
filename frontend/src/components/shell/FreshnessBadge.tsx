import { cn } from '@/lib/cn';
import { formatDateTime } from '@/lib/time';
import { zh } from '@/i18n/zh-CN';
import type { ApiTier, Freshness } from '@/api/types';
import { Badge, type BadgeTone } from '@/components/ui/Badge';

export interface FreshnessBadgeProps {
  freshness?: Freshness | null;
  tier?: ApiTier;
  lagSeconds?: number | null;
  asOf?: string | null;
  stale?: boolean;
  className?: string;
  showDot?: boolean;
}

const TIER_TONE: Record<ApiTier, BadgeTone> = {
  T0: 'ok',
  T1: 'accent',
  T2: 'neutral',
  T3: 'muted',
};

export function FreshnessBadge({
  freshness,
  tier,
  lagSeconds,
  asOf,
  stale = false,
  className,
  showDot = true,
}: FreshnessBadgeProps) {
  const resolvedTier = freshness?.tier ?? tier ?? 'T3';
  const resolvedLag = freshness?.lag_seconds ?? lagSeconds ?? null;
  const resolvedAsOf = freshness?.as_of ?? asOf ?? null;

  const label = stale
    ? zh.freshness.stale
    : resolvedTier === 'T0'
      ? zh.freshness.t0
      : resolvedTier === 'T1'
        ? zh.freshness.t1(resolvedLag ?? 0)
        : resolvedTier === 'T2'
          ? zh.freshness.t2
          : zh.freshness.t3;

  const title = resolvedAsOf
    ? zh.freshness.tooltip(formatDateTime(resolvedAsOf, { includeZone: true }), resolvedLag)
    : undefined;

  return (
    <span title={title} className={cn('inline-flex', className)}>
      <Badge tone={stale ? 'warn' : TIER_TONE[resolvedTier]} size="sm" dot={showDot}>
        {label}
      </Badge>
    </span>
  );
}
