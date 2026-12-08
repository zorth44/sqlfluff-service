import { describe, expect, it } from 'vitest';
import { buildQueryString, filenameFromDisposition } from './client';

describe('buildQueryString', () => {
  it('repeats arrays and skips empty values', () => {
    const query = buildQueryString({
      status: ['PENDING', 'FAILED'],
      page: 2,
      text: '',
      missing: null,
      flag: true,
    });
    expect(query).toBe('status=PENDING&status=FAILED&page=2&flag=true');
  });

  it('returns an empty string without params', () => {
    expect(buildQueryString(undefined)).toBe('');
    expect(buildQueryString({})).toBe('');
  });
});

describe('filenameFromDisposition', () => {
  it('prefers RFC 5987 UTF-8 filenames', () => {
    expect(
      filenameFromDisposition("attachment; filename=fallback.csv; filename*=UTF-8''%E6%A0%B8%E9%AA%8C.csv"),
    ).toBe('核验.csv');
  });

  it('supports quoted and bare filenames', () => {
    expect(filenameFromDisposition('attachment; filename="jobs.csv"')).toBe('jobs.csv');
    expect(filenameFromDisposition('attachment; filename=jobs.csv')).toBe('jobs.csv');
    expect(filenameFromDisposition(null)).toBeNull();
  });
});
