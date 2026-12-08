/**
 * Number and duration formatting.
 *
 * I4: every duration rendered here comes from a server-computed `*_ms` or
 * `*_s` field. This module never receives two timestamps and never subtracts
 * them. The strings use tabular-friendly, instrument-style units (ms, s, m,
 * h, d) so columns stay aligned.
 */

import { zh } from '@/i18n/zh-CN';

export const EMPTY = '—';
export const MINUS = '−';

const integerFormatter = new Intl.NumberFormat('zh-CN', {
  maximumFractionDigits: 0,
});

const compactFormatter = new Intl.NumberFormat('zh-CN', {
  notation: 'compact',
  maximumFractionDigits: 1,
});

export type NumericInput = number | null | undefined;

function usable(value: NumericInput): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatInteger(value: NumericInput, fallback = EMPTY): string {
  return usable(value) ? integerFormatter.format(Math.round(value)) : fallback;
}

export function formatCompactNumber(value: NumericInput, fallback = EMPTY): string {
  if (!usable(value)) return fallback;
  return Math.abs(value) < 10_000 ? integerFormatter.format(value) : compactFormatter.format(value);
}

/** `rate` is a 0..1 ratio as returned by the API (`failure_rate`, `clean_rate`). */
export function formatRate(rate: NumericInput, digits = 1, fallback = EMPTY): string {
  if (!usable(rate)) return fallback;
  return `${(rate * 100).toFixed(digits)}%`;
}

/** For values the API already expresses in percent (e.g. disk usage). */
export function formatPercent(value: NumericInput, digits = 1, fallback = EMPTY): string {
  if (!usable(value)) return fallback;
  return `${value.toFixed(digits)}%`;
}

export function formatSigned(value: NumericInput, formatter: (v: number) => string = formatInteger): string {
  if (!usable(value)) return EMPTY;
  if (value === 0) return formatter(0);
  return `${value > 0 ? '+' : MINUS}${formatter(Math.abs(value))}`;
}

function trimDecimal(value: number, digits: number): string {
  const fixed = value.toFixed(digits);
  return fixed.replace(/\.0+$/, '').replace(/(\.\d*[1-9])0+$/, '$1');
}

export type DurationStyle = 'compact' | 'long';

/**
 * Format a server-provided millisecond duration.
 * compact: 850ms · 1.2s · 3m12s · 2h05m · 4d02h
 * long:    850 毫秒 · 1.2 秒 · 3 分 12 秒 · 2 小时 05 分
 */
export function formatDurationMs(ms: NumericInput, style: DurationStyle = 'compact'): string {
  if (!usable(ms)) return EMPTY;
  const sign = ms < 0 ? MINUS : '';
  const abs = Math.abs(ms);
  const roundedMs = Math.round(abs);

  if (style === 'long') return `${sign}${formatLongDuration(abs)}`;

  if (roundedMs < 1000) return `${sign}${roundedMs}ms`;

  const totalSeconds = abs / 1000;
  if (totalSeconds < 60) {
    return `${sign}${trimDecimal(totalSeconds, totalSeconds < 10 ? 1 : 0)}s`;
  }

  const totalMinutes = Math.floor(totalSeconds / 60);
  const seconds = Math.floor(totalSeconds % 60);
  if (totalMinutes < 60) {
    return `${sign}${totalMinutes}m${String(seconds).padStart(2, '0')}s`;
  }

  const totalHours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (totalHours < 24) {
    return `${sign}${totalHours}h${String(minutes).padStart(2, '0')}m`;
  }

  const days = Math.floor(totalHours / 24);
  const hours = totalHours % 24;
  return `${sign}${days}d${String(hours).padStart(2, '0')}h`;
}

function formatLongDuration(absMs: number): string {
  if (absMs < 1000) return `${Math.round(absMs)} ${zh.units.ms}`;
  const totalSeconds = absMs / 1000;
  if (totalSeconds < 60) return `${trimDecimal(totalSeconds, 1)} ${zh.units.second}`;
  const totalMinutes = Math.floor(totalSeconds / 60);
  const seconds = Math.floor(totalSeconds % 60);
  if (totalMinutes < 60)
    return seconds
      ? `${totalMinutes} ${zh.units.minute} ${String(seconds).padStart(2, '0')} ${zh.units.second}`
      : `${totalMinutes} ${zh.units.minute}`;
  const totalHours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (totalHours < 24)
    return minutes
      ? `${totalHours} ${zh.units.hour} ${String(minutes).padStart(2, '0')} ${zh.units.minute}`
      : `${totalHours} ${zh.units.hour}`;
  const days = Math.floor(totalHours / 24);
  const hours = totalHours % 24;
  return hours
    ? `${days} ${zh.units.day} ${String(hours).padStart(2, '0')} ${zh.units.hour}`
    : `${days} ${zh.units.day}`;
}

/** Format a server-provided second duration. */
export function formatDurationSec(seconds: NumericInput, style: DurationStyle = 'compact'): string {
  if (!usable(seconds)) return EMPTY;
  return formatDurationMs(seconds * 1000, style);
}

/** A server-provided age in seconds, rendered as an age, never computed client-side. */
export function formatAgeSeconds(seconds: NumericInput): string {
  if (!usable(seconds)) return EMPTY;
  if (seconds < 1) return zh.units.justNow;
  return `${formatDurationSec(seconds)} ${zh.units.ago}`;
}

export function formatDriftMs(ms: NumericInput): string {
  if (!usable(ms)) return EMPTY;
  const rounded = Math.round(ms);
  if (rounded === 0) return '0ms';
  return `${rounded > 0 ? '+' : MINUS}${Math.abs(rounded)}ms`;
}

export function formatBytes(bytes: NumericInput): string {
  if (!usable(bytes)) return EMPTY;
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let value = Math.abs(bytes);
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const sign = bytes < 0 ? MINUS : '';
  return `${sign}${trimDecimal(value, value < 10 && unit > 0 ? 1 : 0)} ${units[unit]}`;
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

export function formatRatio(numerator: NumericInput, denominator: NumericInput, digits = 1): string {
  if (!usable(numerator) || !usable(denominator) || denominator <= 0) return EMPTY;
  return formatRate(numerator / denominator, digits);
}
