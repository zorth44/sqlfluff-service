/**
 * Canonical severity model.
 * Order is fixed: BLOCKER > CRITICAL > MAJOR > MINOR > INFO > UNKNOWN.
 * UNKNOWN is always last and is rendered with a hatched texture.
 */

import { zh } from '@/i18n/zh-CN';

export const SEVERITY_ORDER = [
  'BLOCKER',
  'CRITICAL',
  'MAJOR',
  'MINOR',
  'INFO',
  'UNKNOWN',
] as const;

export type SeverityCode = (typeof SEVERITY_ORDER)[number];

/** Minimal shape shared by job severity aggregates and per-task counters. */
export interface SeverityValues {
  blocker?: number | null;
  critical?: number | null;
  major?: number | null;
  minor?: number | null;
  info?: number | null;
  unknown?: number | null;
}

export interface SeverityMeta {
  code: SeverityCode;
  label: string;
  order: number;
  color: string;
  ink: string;
  soft: string;
  hatched: boolean;
}

const cssBase: Record<SeverityCode, string> = {
  BLOCKER: 'var(--sev-blocker)',
  CRITICAL: 'var(--sev-critical)',
  MAJOR: 'var(--sev-major)',
  MINOR: 'var(--sev-minor)',
  INFO: 'var(--sev-info)',
  UNKNOWN: 'var(--sev-unknown)',
};

const cssInk: Record<SeverityCode, string> = {
  BLOCKER: 'var(--sev-blocker-ink)',
  CRITICAL: 'var(--sev-critical-ink)',
  MAJOR: 'var(--sev-major-ink)',
  MINOR: 'var(--sev-minor-ink)',
  INFO: 'var(--sev-info-ink)',
  UNKNOWN: 'var(--sev-unknown-ink)',
};

function softColor(code: SeverityCode): string {
  return `color-mix(in srgb, ${cssBase[code]} 14%, transparent)`;
}

export const SEVERITY_META: Record<SeverityCode, SeverityMeta> = Object.fromEntries(
  SEVERITY_ORDER.map((code, order) => [
    code,
    {
      code,
      label: zh.severity[code],
      order,
      color: cssBase[code],
      ink: cssInk[code],
      soft: softColor(code),
      hatched: code === 'UNKNOWN',
    },
  ]),
) as Record<SeverityCode, SeverityMeta>;

export const SEVERITY_LABELS: Record<SeverityCode, string> = {
  BLOCKER: zh.severity.BLOCKER,
  CRITICAL: zh.severity.CRITICAL,
  MAJOR: zh.severity.MAJOR,
  MINOR: zh.severity.MINOR,
  INFO: zh.severity.INFO,
  UNKNOWN: zh.severity.UNKNOWN,
};

export function isSeverityCode(value: unknown): value is SeverityCode {
  return typeof value === 'string' && (SEVERITY_ORDER as readonly string[]).includes(value.toUpperCase());
}

/** Server null/blank severity is *unmapped*, which the UI shows as UNKNOWN. */
export function toSeverityCode(value: string | null | undefined): SeverityCode {
  if (!value) return 'UNKNOWN';
  const upper = value.toUpperCase();
  return isSeverityCode(upper) ? upper : 'UNKNOWN';
}

export function severityLabel(code: string | null | undefined): string {
  return zh.severity[toSeverityCode(code)];
}

export function severityRank(code: string | null | undefined): number {
  return SEVERITY_META[toSeverityCode(code)].order;
}

export function compareSeverity(a: string | null | undefined, b: string | null | undefined): number {
  return severityRank(a) - severityRank(b);
}

/** Worst (highest-priority) severity in a set. Empty input returns null. */
export function worstSeverity(values: Iterable<string | null | undefined>): SeverityCode | null {
  let worst: SeverityCode | null = null;
  for (const value of values) {
    if (value === null || value === undefined || value === '') continue;
    const code = toSeverityCode(value);
    if (worst === null || SEVERITY_META[code].order < SEVERITY_META[worst].order) {
      worst = code;
    }
  }
  return worst;
}

export interface SeverityRow {
  code: SeverityCode;
  label: string;
  value: number;
  color: string;
  ink: string;
  soft: string;
  hatched: boolean;
}

function valueFor(values: SeverityValues, code: SeverityCode): number {
  const raw = values[code.toLowerCase() as keyof SeverityValues];
  return typeof raw === 'number' && Number.isFinite(raw) && raw > 0 ? raw : 0;
}

/** Canonical-order rows, zeros included. */
export function severityRows(values: SeverityValues | null | undefined): SeverityRow[] {
  const source = values ?? {};
  return SEVERITY_ORDER.map((code) => {
    const meta = SEVERITY_META[code];
    return {
      code,
      label: meta.label,
      value: valueFor(source, code),
      color: meta.color,
      ink: meta.ink,
      soft: meta.soft,
      hatched: meta.hatched,
    };
  });
}

export function severityTotal(values: SeverityValues | null | undefined): number {
  return severityRows(values).reduce((sum, row) => sum + row.value, 0);
}

/** blocking = severity_blocker + severity_critical (KPI §1.6). */
export function blockingCount(values: SeverityValues | null | undefined): number {
  return (values?.blocker ?? 0) + (values?.critical ?? 0);
}

/** Non-zero rows only, canonical order. */
export function nonZeroSeverityRows(values: SeverityValues | null | undefined): SeverityRow[] {
  return severityRows(values).filter((row) => row.value > 0);
}

export function severityCss(code: string | null | undefined, kind: 'base' | 'ink' | 'soft' = 'base'): string {
  const meta = SEVERITY_META[toSeverityCode(code)];
  if (kind === 'ink') return meta.ink;
  if (kind === 'soft') return meta.soft;
  return meta.color;
}
