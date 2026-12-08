import { describe, expect, it } from 'vitest';
import {
  formatAgeFromSeconds,
  formatClock,
  formatDate,
  formatDateTime,
  formatDayLabel,
  formatMonthDay,
  parseIsoParts,
  timestampZone,
} from './time';

describe('timestamp formatting never shifts timezones', () => {
  it('renders console UTC components verbatim', () => {
    expect(formatDateTime('2026-12-09T03:10:04.000000Z')).toBe('2026-12-09 03:10:04');
  });

  it('renders naive source wall time verbatim', () => {
    expect(formatDateTime('2026-12-09T03:10:04.123456')).toBe('2026-12-09 03:10:04');
  });

  it('preserves a zone marker only when asked', () => {
    expect(formatDateTime('2026-12-09T03:10:04Z', { includeZone: true })).toBe(
      '2026-12-09 03:10:04Z',
    );
  });

  it('supports date-only, clock, month-day and day-key labels', () => {
    expect(formatDate('2026-12-09T03:10:04Z')).toBe('2026-12-09');
    expect(formatClock('2026-12-09T03:10:04Z')).toBe('03:10:04');
    expect(formatMonthDay('2026-12-09T03:10:04Z')).toBe('12-09');
    expect(formatDayLabel('2026-12-09')).toBe('12-09');
  });

  it('exposes parts and zone without constructing a Date', () => {
    const parts = parseIsoParts('2026-12-09T03:10:04.123456+08:00');
    expect(parts?.hour).toBe('03');
    expect(parts?.fraction).toBe('123456');
    expect(timestampZone('2026-12-09T03:10:04.123456+08:00')).toBe('+08:00');
  });

  it('returns an em-dash for malformed input', () => {
    expect(formatDateTime('not-a-timestamp')).toBe('—');
    expect(formatDateTime(null)).toBe('—');
  });
});

describe('age display', () => {
  it('uses only the server-provided *_age_s value', () => {
    expect(formatAgeFromSeconds(0)).toBe('刚刚');
    expect(formatAgeFromSeconds(252)).toBe('4m12s 前');
    expect(formatAgeFromSeconds(null)).toBe('—');
  });
});
