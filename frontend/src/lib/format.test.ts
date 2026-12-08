import { describe, expect, it } from 'vitest';
import {
  formatBytes,
  formatDurationMs,
  formatDurationSec,
  formatInteger,
  formatRate,
  formatSigned,
  formatDriftMs,
  formatRatio,
} from './format';

describe('formatInteger', () => {
  it('groups values and keeps zero', () => {
    expect(formatInteger(0)).toBe('0');
    expect(formatInteger(1234567)).toBe('1,234,567');
  });

  it('falls back for null/undefined/NaN', () => {
    expect(formatInteger(null)).toBe('—');
    expect(formatInteger(undefined)).toBe('—');
    expect(formatInteger(Number.NaN)).toBe('—');
  });
});

describe('formatRate', () => {
  it('renders a 0..1 ratio as a percentage', () => {
    expect(formatRate(0.1234)).toBe('12.3%');
    expect(formatRate(1)).toBe('100.0%');
  });

  it('handles a zero denominator via formatRatio', () => {
    expect(formatRatio(3, 0)).toBe('—');
    expect(formatRatio(1, 4)).toBe('25.0%');
  });
});

describe('formatDurationMs', () => {
  it('uses instrument-style units by magnitude', () => {
    expect(formatDurationMs(850)).toBe('850ms');
    expect(formatDurationMs(1_200)).toBe('1.2s');
    expect(formatDurationMs(9_000)).toBe('9s');
    expect(formatDurationMs(192_000)).toBe('3m12s');
    expect(formatDurationMs(7_500_000)).toBe('2h05m');
    expect(formatDurationMs(4 * 86_400_000 + 2 * 3_600_000)).toBe('4d02h');
  });

  it('renders long Chinese units for detail surfaces', () => {
    expect(formatDurationMs(1_200, 'long')).toBe('1.2 秒');
    expect(formatDurationMs(192_000, 'long')).toBe('3 分 12 秒');
  });

  it('only ever formats a server-provided duration', () => {
    expect(formatDurationMs(null)).toBe('—');
    expect(formatDurationMs(undefined)).toBe('—');
  });
});

describe('formatDurationSec', () => {
  it('converts only an already-computed second value', () => {
    expect(formatDurationSec(252)).toBe('4m12s');
    expect(formatDurationSec(0.45)).toBe('450ms');
    expect(formatDurationSec(null)).toBe('—');
  });
});

describe('signed values', () => {
  it('uses a true minus sign and explicit plus', () => {
    expect(formatSigned(12)).toBe('+12');
    expect(formatSigned(-12)).toBe('−12');
    expect(formatSigned(0)).toBe('0');
  });

  it('formats drift in milliseconds', () => {
    expect(formatDriftMs(-138_000)).toBe('−138000ms');
    expect(formatDriftMs(0)).toBe('0ms');
  });
});

describe('formatBytes', () => {
  it('scales binary units', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1024)).toBe('1 KiB');
    expect(formatBytes(1024 * 1024 * 1.5)).toBe('1.5 MiB');
  });
});
