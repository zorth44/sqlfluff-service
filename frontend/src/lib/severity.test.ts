import { describe, expect, it } from 'vitest';
import {
  SEVERITY_META,
  SEVERITY_ORDER,
  blockingCount,
  compareSeverity,
  nonZeroSeverityRows,
  severityRank,
  severityRows,
  severityTotal,
  toSeverityCode,
  worstSeverity,
} from './severity';

describe('canonical severity order', () => {
  it('is BLOCKER > CRITICAL > MAJOR > MINOR > INFO > UNKNOWN', () => {
    expect(SEVERITY_ORDER).toEqual([
      'BLOCKER',
      'CRITICAL',
      'MAJOR',
      'MINOR',
      'INFO',
      'UNKNOWN',
    ]);
    expect(severityRank('BLOCKER')).toBeLessThan(severityRank('CRITICAL'));
    expect(severityRank('INFO')).toBeLessThan(severityRank('UNKNOWN'));
  });

  it('normalizes lower-case server values and nulls', () => {
    expect(toSeverityCode('critical')).toBe('CRITICAL');
    expect(toSeverityCode(null)).toBe('UNKNOWN');
    expect(toSeverityCode('not-a-severity')).toBe('UNKNOWN');
  });

  it('UNKNOWN is last and hatched', () => {
    const rows = severityRows({ blocker: 1, unknown: 2 });
    expect(rows[rows.length - 1]?.code).toBe('UNKNOWN');
    expect(SEVERITY_META.UNKNOWN.hatched).toBe(true);
    expect(SEVERITY_META.BLOCKER.hatched).toBe(false);
  });
});

describe('aggregation helpers', () => {
  it('picks the worst severity and ignores empty values', () => {
    expect(worstSeverity([])).toBeNull();
    expect(worstSeverity([null, undefined, ''])).toBeNull();
    expect(worstSeverity(['MINOR', 'BLOCKER', 'INFO'])).toBe('BLOCKER');
    expect(worstSeverity(['MINOR', null])).toBe('MINOR');
  });

  it('blocking = blocker + critical', () => {
    expect(blockingCount({ blocker: 2, critical: 3, major: 99 })).toBe(5);
    expect(blockingCount(null)).toBe(0);
  });

  it('totals the six severity counters only', () => {
    expect(severityTotal({ info: 1, minor: 2, major: 3, blocker: 4, critical: 5, unknown: 6 })).toBe(21);
  });

  it('filters zero rows for stacked bars without reordering', () => {
    const rows = nonZeroSeverityRows({ info: 1, minor: 0, blocker: 2 });
    expect(rows.map((row) => row.code)).toEqual(['BLOCKER', 'INFO']);
  });

  it('compares in canonical order', () => {
    expect(compareSeverity('BLOCKER', 'MINOR')).toBeLessThan(0);
    expect(compareSeverity('UNKNOWN', 'INFO')).toBeGreaterThan(0);
  });
});
