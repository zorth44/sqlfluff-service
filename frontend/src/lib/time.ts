/**
 * Timestamp display.
 *
 * The console never derives durations from timestamps (I4). This module only
 * renders the wall-clock components exactly as the server sent them — it does
 * not convert between timezones, which keeps source-DB wall times and console
 * UTC times from being silently shifted. A trailing `Z`/offset is preserved
 * as a zone marker; use the Clock panel for the full clock story.
 */

import { formatAgeSeconds } from './format';
import { zh } from '@/i18n/zh-CN';

const ISO_RE =
  /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.(\d{1,9}))?)?(Z|[+-]\d{2}:?\d{2})?$/;

export interface IsoParts {
  year: string;
  month: string;
  day: string;
  hour: string;
  minute: string;
  second: string;
  fraction: string | null;
  zone: string | null;
}

export function parseIsoParts(iso: string | null | undefined): IsoParts | null {
  if (!iso) return null;
  const match = ISO_RE.exec(iso.trim());
  if (!match) return null;
  return {
    year: match[1],
    month: match[2],
    day: match[3],
    hour: match[4] ?? '00',
    minute: match[5] ?? '00',
    second: match[6] ?? '00',
    fraction: match[7] ?? null,
    zone: match[8] ?? null,
  };
}

export function isZuluTimestamp(iso: string | null | undefined): boolean {
  return parseIsoParts(iso)?.zone === 'Z';
}

export function timestampZone(iso: string | null | undefined): string | null {
  return parseIsoParts(iso)?.zone ?? null;
}

export interface DateTimeOptions {
  seconds?: boolean;
  includeZone?: boolean;
  dateOnly?: boolean;
}

/** `2026-12-08 10:00:00` (never timezone-converted). */
export function formatDateTime(iso: string | null | undefined, options: DateTimeOptions = {}): string {
  const parts = parseIsoParts(iso);
  if (!parts) return '—';
  const { seconds = true, includeZone = false, dateOnly = false } = options;
  if (dateOnly) return `${parts.year}-${parts.month}-${parts.day}`;
  const time = seconds
    ? `${parts.hour}:${parts.minute}:${parts.second}`
    : `${parts.hour}:${parts.minute}`;
  const zone = includeZone && parts.zone ? (parts.zone === 'Z' ? 'Z' : ` ${parts.zone}`) : '';
  return `${parts.year}-${parts.month}-${parts.day} ${time}${zone}`;
}

export function formatDate(iso: string | null | undefined): string {
  return formatDateTime(iso, { dateOnly: true });
}

export function formatMonthDay(iso: string | null | undefined): string {
  const parts = parseIsoParts(iso);
  return parts ? `${parts.month}-${parts.day}` : '—';
}

export function formatClock(iso: string | null | undefined, seconds = true): string {
  const parts = parseIsoParts(iso);
  if (!parts) return '—';
  return seconds
    ? `${parts.hour}:${parts.minute}:${parts.second}`
    : `${parts.hour}:${parts.minute}`;
}

/** The exact ISO string for tooltips; canonical evidence, untouched. */
export function formatIsoExact(iso: string | null | undefined): string {
  return iso ?? '—';
}

/** Human age from a server-provided `*_age_s` value. */
export const formatAgeFromSeconds = formatAgeSeconds;

/** A YYYY-MM-DD day key (from T2 rollups) rendered without Date math. */
export function formatDayLabel(day: string | null | undefined): string {
  if (!day) return '—';
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  return match ? `${match[2]}-${match[3]}` : day;
}

export function formatDayLong(day: string | null | undefined): string {
  if (!day) return '—';
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  return match
    ? `${match[1]} ${zh.units.year} ${match[2]} ${zh.units.month} ${match[3]} ${zh.units.dayOfMonth}`
    : day;
}

/** Display-only range; does not compute elapsed time. */
export function formatTimestampRange(
  start: string | null | undefined,
  end: string | null | undefined,
): string {
  if (!start && !end) return '—';
  return `${formatDateTime(start, { seconds: false })} → ${formatDateTime(end, { seconds: false })}`;
}
