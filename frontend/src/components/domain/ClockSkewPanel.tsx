import { AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import type { ClockInfo } from '@/api/types';
import { zh } from '@/i18n/zh-CN';
import { cn } from '@/lib/cn';
import { formatDriftMs, formatDurationSec, formatSigned, formatInteger } from '@/lib/format';
import { formatDateTime } from '@/lib/time';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Card } from '@/components/ui/Card';

export interface ClockSkewPanelProps {
  clock: ClockInfo;
  className?: string;
}

const VERDICT_TONE: Record<ClockInfo['verdict'], BadgeTone> = {
  ok: 'ok',
  skew_detected: 'warn',
  unknown: 'muted',
};

const SKEW_THRESHOLD_MS = 120_000;

export function ClockSkewPanel({ clock, className }: ClockSkewPanelProps) {
  const skewed =
    clock.verdict === 'skew_detected' ||
    (clock.drift_ms !== null && Math.abs(clock.drift_ms) > SKEW_THRESHOLD_MS);
  const unknown = clock.verdict === 'unknown';
  const tone = skewed ? 'warn' : unknown ? 'neutral' : 'ok';
  const bannerClass = {
    ok: 'border-[color-mix(in_srgb,var(--ok)_30%,transparent)] bg-ok-soft text-ok-ink',
    warn: 'border-[color-mix(in_srgb,var(--warn)_30%,transparent)] bg-warn-soft text-warn-ink',
    neutral: 'border-line bg-panel2 text-muted',
  }[tone];
  const banner =
    tone === 'ok'
      ? { icon: CheckCircle2, text: zh.clock.okBanner }
      : tone === 'warn'
        ? { icon: AlertTriangle, text: zh.clock.skewedBanner }
        : { icon: Info, text: zh.clock.unknownBanner };
  const BannerIcon = banner.icon;

  return (
    <Card className={cn('overflow-hidden', className)}>
      <div className={cn('flex items-start gap-2 border-b px-4 py-2.5 text-[10.5px] leading-relaxed', bannerClass)}>
        <BannerIcon size={12} strokeWidth={1.9} className="mt-0.5 shrink-0" />
        <span>{banner.text}</span>
      </div>

      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-[13px] font-semibold tracking-[-0.005em] text-ink">
              {zh.clock.title}
            </h3>
            <p className="mt-1 text-[11px] text-muted">{zh.clock.subtitle}</p>
          </div>
          <Badge tone={VERDICT_TONE[clock.verdict]} dot>
            {zh.clock.verdicts[clock.verdict]}
          </Badge>
        </div>

        <dl className="mt-3 grid grid-cols-1 gap-x-8 sm:grid-cols-2">
          <SpecRow label={zh.clock.sessionTz} value={clock.source_session_tz ?? '—'} />
          <SpecRow label={zh.clock.globalTz} value={clock.source_global_tz ?? '—'} />
          <SpecRow
            label={zh.clock.dbNow}
            value={formatDateTime(clock.db_now, { includeZone: true })}
          />
          <SpecRow
            label={zh.clock.dbUtcNow}
            value={formatDateTime(clock.db_utc_now, { includeZone: true })}
          />
          <SpecRow
            label={zh.clock.consoleNow}
            value={formatDateTime(clock.console_utc_now, { includeZone: true })}
          />
          <SpecRow
            label={zh.clock.drift}
            value={formatDriftMs(clock.drift_ms)}
            tone={skewed ? 'warn' : 'default'}
          />
        </dl>

        <div className="mt-4 border-t border-line pt-3">
          <div className="eyebrow mb-2">{zh.clock.canary}</div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <CanaryStat label={zh.clock.checked} value={formatInteger(clock.canary.checked)} />
            <CanaryStat
              label={zh.clock.negativeDurations}
              value={formatInteger(clock.canary.negative_durations)}
              tone={clock.canary.negative_durations > 0 ? 'danger' : 'default'}
            />
            <CanaryStat
              label={zh.clock.detectedOffset}
              value={formatSigned(clock.canary.detected_offset_s, (value) =>
                formatDurationSec(value),
              )}
              tone={
                clock.canary.detected_offset_s !== null ? 'warn' : 'default'
              }
            />
            <CanaryStat label={zh.clock.samples} value={formatInteger(clock.canary.samples)} />
          </div>
        </div>

        <p className="mt-3 text-[10px] leading-relaxed text-faint">{zh.clock.offsetNote}</p>
      </div>
    </Card>
  );
}

function SpecRow({
  label,
  value,
  tone = 'default',
}: {
  label: string;
  value: string;
  tone?: 'default' | 'warn';
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line py-1.5">
      <dt className="shrink-0 text-[10px] text-faint">{label}</dt>
      <dd
        className={cn(
          'mono tnum min-w-0 truncate text-[10.5px]',
          tone === 'warn' ? 'text-warn-ink' : 'text-muted',
        )}
        title={value}
      >
        {value}
      </dd>
    </div>
  );
}

function CanaryStat({
  label,
  value,
  tone = 'default',
}: {
  label: string;
  value: string;
  tone?: 'default' | 'warn' | 'danger';
}) {
  return (
    <div className="panel-inset px-2 py-1.5">
      <div className="truncate text-[10px] text-faint">{label}</div>
      <div
        className={cn(
          'mono tnum mt-1 text-[12px]',
          tone === 'danger' ? 'text-danger-ink' : tone === 'warn' ? 'text-warn-ink' : 'text-ink',
        )}
      >
        {value}
      </div>
    </div>
  );
}
