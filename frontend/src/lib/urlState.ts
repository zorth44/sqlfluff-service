import { useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { z } from 'zod';

/**
 * URL filter state, validated by zod.
 *
 * - Unknown query parameters are dropped.
 * - Repeated parameters become arrays.
 * - Invalid values fall back to the schema defaults.
 * - Changing a non-page filter resets `page` to 1 unless the patch sets it.
 * - Serialization omits values equal to their defaults, keeping URLs sparse.
 */

type AnyZod = z.ZodType;
type ShapeMap = Record<string, AnyZod>;

function getShape(schema: AnyZod): ShapeMap | null {
  const candidate = schema as unknown as { shape?: ShapeMap };
  return candidate.shape ?? null;
}

function parseField(field: AnyZod, raws: string[]): unknown {
  const candidates: unknown[] = [];
  if (raws.length > 1) candidates.push(raws);
  for (const raw of raws) {
    candidates.push(raw);
    if (raw === '1' || raw === '0') candidates.push(raw === '1');
    else if (raw === 'true' || raw === 'false') candidates.push(raw === 'true');
    if (raw.trim() !== '' && Number.isFinite(Number(raw))) candidates.push(Number(raw));
  }
  if (raws.length === 1) candidates.push(raws);
  for (const candidate of candidates) {
    const result = field.safeParse(candidate);
    if (result.success) return result.data;
  }
  return undefined;
}

function defaultsFor<T extends AnyZod>(schema: T): z.infer<T> {
  const result = schema.safeParse({});
  return (result.success ? result.data : {}) as z.infer<T>;
}

export function parseUrlFilters<T extends AnyZod>(
  search: string | URLSearchParams,
  schema: T,
): z.infer<T> {
  const params = typeof search === 'string' ? new URLSearchParams(search) : search;
  const shape = getShape(schema);
  const candidate: Record<string, unknown> = {};
  if (shape) {
    for (const key of Object.keys(shape)) {
      const raws = params.getAll(key).filter((value) => value !== '');
      if (raws.length === 0) continue;
      const parsed = parseField(shape[key], raws);
      if (parsed !== undefined) candidate[key] = parsed;
    }
  }
  const defaults = defaultsFor(schema);
  // Field-level parsing already applied transforms and validation. Re-running
  // the object schema would feed transformed output (e.g. boolean) back into
  // an enum input, so merge the validated field values with defaults instead.
  return { ...(defaults as Record<string, unknown>), ...candidate } as z.infer<T>;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function valuesEqual(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((item, index) => valuesEqual(item, b[index]));
  }
  return a === b;
}

/** Serialize only non-default values. Object keys are sorted for stability. */
export function serializeFilters(
  filters: Record<string, unknown>,
  defaults?: Record<string, unknown>,
): URLSearchParams {
  const params = new URLSearchParams();
  const keys = Object.keys(filters).sort();
  for (const key of keys) {
    const value = filters[key];
    if (defaults && valuesEqual(value, defaults[key])) continue;
    if (value === null || value === undefined || value === '') continue;
    if (Array.isArray(value)) {
      if (value.length === 0) continue;
      for (const item of value) {
        if (item === null || item === undefined || item === '') continue;
        params.append(key, String(item));
      }
      continue;
    }
    if (typeof value === 'boolean') {
      params.set(key, value ? '1' : '0');
      continue;
    }
    if (typeof value === 'number') {
      if (Number.isFinite(value)) params.set(key, String(value));
      continue;
    }
    if (typeof value === 'string') {
      params.set(key, value);
    }
  }
  return params;
}

/** Stable key material for TanStack Query: sorted, JSON-safe, empty-aware. */
export function stableParamsKey(params: unknown): string {
  const canonical = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(canonical);
    if (isPlainObject(value)) {
      const out: Record<string, unknown> = {};
      for (const key of Object.keys(value).sort()) {
        const item = value[key];
        if (item === null || item === undefined || item === '' || (Array.isArray(item) && item.length === 0)) {
          continue;
        }
        out[key] = canonical(item);
      }
      return out;
    }
    return value;
  };
  return JSON.stringify(canonical(params));
}

export interface SetUrlStateOptions {
  replace?: boolean;
  /** Defaults to true; a patch that explicitly includes `page` wins. */
  resetPage?: boolean;
}

export interface UrlStateResult<T> {
  value: T;
  defaults: T;
  setValue: (patch: Partial<T> | ((prev: T) => T), options?: SetUrlStateOptions) => void;
  reset: (options?: Pick<SetUrlStateOptions, 'replace'>) => void;
  isDefault: boolean;
}

export function useUrlState<T extends AnyZod>(schema: T): UrlStateResult<z.infer<T>> {
  const [searchParams, setSearchParams] = useSearchParams();
  const search = searchParams.toString();

  const defaults = useMemo(() => defaultsFor(schema), [schema]);
  const value = useMemo(
    () => parseUrlFilters(search, schema),
    [search, schema],
  );

  const setValue = useCallback(
    (patch: Partial<z.infer<T>> | ((prev: z.infer<T>) => z.infer<T>), options: SetUrlStateOptions = {}) => {
      const previous = value;
      const next = (
        typeof patch === 'function' ? patch(previous) : { ...(previous as object), ...patch }
      ) as z.infer<T>;
      const record = next as Record<string, unknown>;
      const previousRecord = previous as Record<string, unknown>;
      const explicitPage =
        options.resetPage === false ||
        (typeof patch === 'object' && patch !== null && 'page' in (patch as object));

      if (!explicitPage && 'page' in record) {
        const withoutPage = (source: Record<string, unknown>) => {
          const copy: Record<string, unknown> = { ...source };
          delete copy.page;
          return JSON.stringify(
            Object.keys(copy)
              .sort()
              .map((key) => [key, copy[key]]),
          );
        };
        if (withoutPage(record) !== withoutPage(previousRecord)) {
          record.page = 1;
        }
      }

      const params = serializeFilters(
        record,
        defaults as Record<string, unknown>,
      );
      const nextSearch = params.toString();
      if (nextSearch === search) return;
      setSearchParams(params, { replace: options.replace ?? true });
    },
    [value, defaults, search, setSearchParams],
  );

  const reset = useCallback(
    (options: Pick<SetUrlStateOptions, 'replace'> = {}) => {
      setSearchParams(new URLSearchParams(), { replace: options.replace ?? true });
    },
    [setSearchParams],
  );

  const isDefault = useMemo(
    () =>
      serializeFilters(value as Record<string, unknown>, defaults as Record<string, unknown>).toString() === '',
    [value, defaults],
  );

  return { value, defaults, setValue, reset, isDefault };
}

/** Spec name for the shared hook. */
export const useUrlFilters = useUrlState;
