import { zh } from '@/i18n/zh-CN';
import type { OpsErrorBody, OpsErrorCode } from './types';

/**
 * Thin typed fetch wrapper for the BFF.
 *
 * - Always sends cookies (`credentials: "include"`).
 * - Mirrors the `ops_csrf` cookie into `X-Ops-CSRF` for unsafe methods.
 * - Converts every non-2xx response into a typed `OpsApiError`.
 * - On 401, notifies the auth provider and hard-redirects to `/login?next=…`
 *   unless the caller opted out (session probes, login attempts).
 */

export const API_BASE =
  (import.meta.env.VITE_OPS_API_BASE as string | undefined)?.replace(/\/+$/, '') ?? '/ops-api/v1';

export const UNAUTHORIZED_EVENT = 'ops:unauthorized';
export const CSRF_HEADER = 'X-Ops-CSRF';
export const CSRF_COOKIE = 'ops_csrf';

export class OpsApiError extends Error {
  readonly status: number;
  readonly code: OpsErrorCode | string;
  readonly requestId: string | null;
  readonly details: Record<string, unknown> | null;

  constructor(
    status: number,
    code: OpsErrorCode | string,
    message: string,
    options: { requestId?: string | null; details?: Record<string, unknown> | null } = {},
  ) {
    super(message);
    this.name = 'OpsApiError';
    this.status = status;
    this.code = code;
    this.requestId = options.requestId ?? null;
    this.details = options.details ?? null;
  }

  get isAuthError(): boolean {
    return this.status === 401;
  }

  get isForbidden(): boolean {
    return this.status === 403;
  }
}

/* ------------------------------------------------------------------ */
/* CSRF and redirects                                                  */
/* ------------------------------------------------------------------ */

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (!trimmed.startsWith(prefix)) continue;
    const raw = trimmed.slice(prefix.length);
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }
  return null;
}

export function getCsrfToken(): string | null {
  return readCookie(CSRF_COOKIE);
}

function notifyUnauthorized(): void {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
}

function redirectToLogin(): void {
  if (typeof window === 'undefined') return;
  if (window.location.pathname === '/login') return;
  const next = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  window.location.replace(`/login?next=${encodeURIComponent(next)}`);
}

/* ------------------------------------------------------------------ */
/* Query serialization                                                 */
/* ------------------------------------------------------------------ */

function appendValue(search: URLSearchParams, key: string, value: unknown): void {
  if (value === null || value === undefined || value === '') return;
  if (Array.isArray(value)) {
    for (const item of value) appendValue(search, key, item);
    return;
  }
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    search.append(key, String(value));
  }
}

/** Arrays are repeated (`?status=A&status=B`); null/undefined/'' are skipped. */
export function buildQueryString(query?: object): string {
  if (!query) return '';
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    appendValue(search, key, value);
  }
  return search.toString();
}

/* ------------------------------------------------------------------ */
/* Requests                                                            */
/* ------------------------------------------------------------------ */

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export interface RequestOptions {
  method?: HttpMethod;
  query?: object;
  body?: unknown;
  headers?: HeadersInit;
  signal?: AbortSignal;
  /** Do not dispatch the global 401 handler / redirect. */
  skipAuthRedirect?: boolean;
  accept?: string;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  );
}

function isRawBody(body: unknown): body is BodyInit {
  return (
    typeof body === 'string' ||
    (typeof FormData !== 'undefined' && body instanceof FormData) ||
    (typeof Blob !== 'undefined' && body instanceof Blob) ||
    (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams) ||
    (typeof ArrayBuffer !== 'undefined' && body instanceof ArrayBuffer)
  );
}

function statusFallbackCode(status: number): OpsErrorCode {
  if (status === 400 || status === 422) return 'VALIDATION_ERROR';
  if (status === 401) return 'AUTH_REQUIRED';
  if (status === 403) return 'FORBIDDEN';
  if (status === 404) return 'NOT_FOUND';
  if (status === 409) return 'CONFLICT_STATE_CHANGED';
  if (status === 429) return 'RATE_LIMITED';
  if (status === 502) return 'UPSTREAM_ERROR';
  if (status === 503) return 'SOURCE_UNAVAILABLE';
  if (status === 504) return 'UPSTREAM_TIMEOUT';
  return 'INTERNAL';
}

function fallbackMessage(status: number): string {
  if (status === 401) return zh.errors.AUTH_REQUIRED;
  if (status === 403) return zh.errors.FORBIDDEN;
  if (status === 404) return zh.errors.NOT_FOUND;
  if (status === 409) return zh.errors.CONFLICT_STATE_CHANGED;
  if (status === 429) return zh.errors.RATE_LIMITED;
  return zh.errors.INTERNAL;
}

interface ParsedError {
  body: OpsErrorBody | null;
  text: string | null;
}

async function parseErrorPayload(response: Response): Promise<ParsedError> {
  let text: string | null = null;
  try {
    text = await response.text();
  } catch {
    return { body: null, text: null };
  }
  if (!text) return { body: null, text: null };
  try {
    const parsed = JSON.parse(text) as unknown;
    if (
      typeof parsed === 'object' &&
      parsed !== null &&
      'error' in parsed &&
      typeof (parsed as OpsErrorBody).error === 'object'
    ) {
      return { body: parsed as OpsErrorBody, text: null };
    }
  } catch {
    // non-JSON error body
  }
  return { body: null, text };
}

async function requestResponse(path: string, options: RequestOptions): Promise<Response> {
  const method = options.method ?? 'GET';
  const headers = new Headers(options.headers ?? {});
  if (!headers.has('Accept')) headers.set('Accept', options.accept ?? 'application/json');

  const unsafe = method !== 'GET';
  if (unsafe) {
    const csrf = getCsrfToken();
    if (csrf) headers.set(CSRF_HEADER, csrf);
  }

  let body: BodyInit | undefined;
  if (options.body !== undefined) {
    if (isRawBody(options.body)) {
      body = options.body;
    } else {
      headers.set('Content-Type', 'application/json');
      body = JSON.stringify(options.body);
    }
  }

  const query = buildQueryString(options.query);
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}${query ? `?${query}` : ''}`;

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      credentials: 'include',
      headers,
      body,
      signal: options.signal,
      cache: 'no-store',
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new OpsApiError(0, 'NETWORK_ERROR', zh.errors.NETWORK_ERROR, {});
  }

  if (!response.ok) {
    const { body: envelope, text } = await parseErrorPayload(response);
    const requestId = envelope?.error.request_id ?? response.headers.get('X-Request-ID');
    const code = envelope?.error.code ?? statusFallbackCode(response.status);
    const message =
      envelope?.error.message ??
      (text ? text.slice(0, 300) : fallbackMessage(response.status));
    const apiError = new OpsApiError(response.status, code, message, {
      requestId,
      details: envelope?.error.details ?? null,
    });

    if (response.status === 401 && !options.skipAuthRedirect) {
      notifyUnauthorized();
      redirectToLogin();
    }
    throw apiError;
  }

  return response;
}

/* ------------------------------------------------------------------ */
/* Public verbs                                                        */
/* ------------------------------------------------------------------ */

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await requestResponse(path, options);
  if (response.status === 204) return undefined as T;

  const contentType = response.headers.get('Content-Type') ?? '';
  const text = await response.text();
  if (!text) return undefined as T;

  if (contentType.includes('application/json')) {
    try {
      return JSON.parse(text) as T;
    } catch {
      throw new OpsApiError(response.status, 'UPSTREAM_BAD_RESPONSE', zh.errors.UPSTREAM_BAD_RESPONSE, {
        requestId: response.headers.get('X-Request-ID'),
      });
    }
  }
  return text as T;
}

export function apiGet<T>(
  path: string,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiFetch<T>(path, { ...options, method: 'GET' });
}

export function apiPost<T>(
  path: string,
  body?: unknown,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiFetch<T>(path, { ...options, method: 'POST', body });
}

export function apiPut<T>(
  path: string,
  body?: unknown,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiFetch<T>(path, { ...options, method: 'PUT', body });
}

export function apiPatch<T>(
  path: string,
  body?: unknown,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiFetch<T>(path, { ...options, method: 'PATCH', body });
}

export function apiDelete<T>(
  path: string,
  body?: unknown,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<T> {
  return apiFetch<T>(path, { ...options, method: 'DELETE', body });
}

/* ------------------------------------------------------------------ */
/* Downloads                                                           */
/* ------------------------------------------------------------------ */

export interface DownloadResult {
  blob: Blob;
  filename: string | null;
  masked: boolean;
  contentType: string | null;
}

export function filenameFromDisposition(disposition: string | null): string | null {
  if (!disposition) return null;
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (utf8?.[1]) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      return utf8[1];
    }
  }
  const quoted = /filename="([^"]+)"/i.exec(disposition);
  if (quoted?.[1]) return quoted[1];
  const bare = /filename=([^;]+)/i.exec(disposition);
  return bare?.[1]?.trim() ?? null;
}

export async function apiDownload(
  path: string,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<DownloadResult> {
  const response = await requestResponse(path, {
    ...options,
    method: 'GET',
    accept: options.accept ?? 'text/csv, application/octet-stream;q=0.9, */*;q=0.8',
  });
  const blob = await response.blob();
  return {
    blob,
    filename: filenameFromDisposition(response.headers.get('Content-Disposition')),
    masked: response.headers.get('X-Ops-Masked') === 'true',
    contentType: response.headers.get('Content-Type'),
  };
}

/* ------------------------------------------------------------------ */
/* Operation ids                                                       */
/* ------------------------------------------------------------------ */

export function newOperationId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0;
    const value = char === 'x' ? random : (random & 0x3) | 0x8;
    return value.toString(16);
  });
}
