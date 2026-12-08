import { describe, expect, it } from 'vitest';
import { z } from 'zod';
import { parseUrlFilters, serializeFilters, stableParamsKey } from './urlState';

const schema = z.object({
  page: z.coerce.number().int().min(1).default(1),
  status: z.array(z.string()).default([]),
  dialect: z.string().default(''),
  only_problematic: z
    .enum(['1', '0'])
    .default('0')
    .transform((value) => value === '1'),
});

describe('parseUrlFilters', () => {
  it('parses repeated params into arrays and applies defaults', () => {
    const parsed = parseUrlFilters(
      'page=2&status=PROCESSING&status=FAILED&dialect=hive&only_problematic=1',
      schema,
    );
    expect(parsed).toEqual({
      page: 2,
      status: ['PROCESSING', 'FAILED'],
      dialect: 'hive',
      only_problematic: true,
    });
  });

  it('drops unknown params and invalid values', () => {
    const parsed = parseUrlFilters('page=oops&bogus=1&status=A', schema);
    expect(parsed.page).toBe(1);
    expect(parsed.status).toEqual(['A']);
    expect('bogus' in parsed).toBe(false);
  });

  it('accepts URLSearchParams input', () => {
    const parsed = parseUrlFilters(new URLSearchParams('dialect=gbase8a'), schema);
    expect(parsed.dialect).toBe('gbase8a');
  });
});

describe('serializeFilters', () => {
  it('omits defaults and empty values, sorts keys, repeats arrays', () => {
    const params = serializeFilters(
      {
        page: 1,
        status: ['FAILED', 'PENDING'],
        dialect: '',
        only_problematic: false,
      },
      { page: 1, status: [], dialect: '', only_problematic: false },
    );
    expect(params.toString()).toBe('status=FAILED&status=PENDING');
  });

  it('encodes booleans as 1/0', () => {
    const params = serializeFilters({ only_problematic: true, page: 3 });
    expect(params.get('only_problematic')).toBe('1');
    expect(params.get('page')).toBe('3');
  });
});

describe('stableParamsKey', () => {
  it('is invariant to key order and ignores empty values', () => {
    const a = stableParamsKey({ b: 2, a: 1, empty: '', list: [], skip: null });
    const b = stableParamsKey({ a: 1, b: 2 });
    expect(a).toBe(b);
  });

  it('preserves array order', () => {
    expect(stableParamsKey({ s: ['A', 'B'] })).not.toBe(stableParamsKey({ s: ['B', 'A'] }));
  });
});
