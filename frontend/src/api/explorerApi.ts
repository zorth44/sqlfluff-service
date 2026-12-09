/**
 * Super Query Workbench API — mirrors `backend/app/api/routers/explorer.py`
 * and `backend/app/services/explorer_service.py` field-for-field.
 *
 * Endpoints:
 *   GET    /explorer/tasks                 · GET  /explorer/tasks/export.csv
 *   GET    /explorer/violations            · GET  /explorer/violations/export.csv
 *   GET    /explorer/sql/templates
 *   POST   /explorer/sql/run               · POST /explorer/sql/export.csv
 *   GET    /explorer/sql/saved             · POST /explorer/sql/saved
 *   DELETE /explorer/sql/saved/{query_id}
 *   GET    /explorer/sql/history
 *
 * Server snake_case is preserved verbatim. The POST CSV export returns a
 * streamed blob, so it cannot use `apiDownload` (GET-only); `postForDownload`
 * below mirrors the client's credential/CSRF/error-envelope behaviour.
 */

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {
  API_BASE,
  CSRF_HEADER,
  UNAUTHORIZED_EVENT,
  apiDelete,
  apiDownload,
  apiGet,
  apiPost,
  filenameFromDisposition,
  getCsrfToken,
  OpsApiError,
  type DownloadResult,
} from './client';
import type { ListEnvelope, OpsErrorBody } from './types';
import { stableParamsKey } from '@/lib/urlState';
import { zh } from '@/i18n/zh-CN';

/* ------------------------------------------------------------------ */
/* Query types (exactly the router's query parameters)                 */
/* ------------------------------------------------------------------ */

export type ExplorerTaskSort =
  | 'updated_at'
  | 'created_at'
  | 'violations'
  | 'blocking'
  | 'sql_lines'
  | 'file_name'
  | 'task_id';

export interface ExplorerTasksQuery {
  /** Router accepts `q` or `text`; both are passed to the service as `text`. */
  q?: string;
  text?: string;
  status?: string;
  failure_class?: string;
  product_name?: string;
  user_id?: string;
  dialect?: string;
  boc_batch_number?: string;
  /** Router `ge=0`. */
  min_violations?: number;
  only_blocking?: boolean;
  /** Router `ge=1, le=31` (default 7). */
  window_days?: number;
  sort?: ExplorerTaskSort;
  order?: 'asc' | 'desc';
  page?: number;
  /** Router `ge=1, le=100`. */
  page_size?: number;
}

export interface ExplorerViolationsQuery {
  rule_code?: string;
  severity_level?: string;
  include_appealed?: boolean;
  /** Router accepts `q` or `text`. */
  q?: string;
  text?: string;
  product_name?: string;
  user_id?: string;
  dialect?: string;
  boc_batch_number?: string;
  /** Router `ge=1, le=31` (default 7). */
  window_days?: number;
  page?: number;
  /** Router `ge=1, le=100`. */
  page_size?: number;
}

export interface ExplorerHistoryQuery {
  page?: number;
  /** Router `ge=1, le=100`. */
  page_size?: number;
}

/* ------------------------------------------------------------------ */
/* Response DTOs                                                       */
/* ------------------------------------------------------------------ */

/** `read_model_tasks` columns + the joined `read_model_jobs` projection. */
export interface ExplorerTaskRow {
  task_id: string;
  job_id: string;
  status: string;
  source_file_path: string | null;
  file_name: string | null;
  sql_lines: number | null;
  total_violations: number | null;
  critical_violations_legacy: number | null;
  sev_info: number | null;
  sev_minor: number | null;
  sev_major: number | null;
  sev_blocker: number | null;
  sev_critical: number | null;
  sev_unknown: number | null;
  priority: number | null;
  attempt_count: number | null;
  retry_count: number | null;
  error_message: string | null;
  last_error: string | null;
  failure_class: string | null;
  is_skipped_invalid: number;
  result_file_path: string | null;
  claim_id: string | null;
  worker_id: string | null;
  claimed_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  next_attempt_at: string | null;
  lease_expires_at: string | null;
  src_created_at: string | null;
  src_updated_at: string | null;
  first_seen_at: string;
  last_synced_at: string;
  /* joined job dimensions */
  job_status: string;
  product_name: string;
  user_id: string;
  dialect: string;
  boc_batch_number: string | null;
  job_created_at: string;
  job_error_message: string | null;
}

/** `linting_violations` columns + `_attach_job_dimensions` when a job is found. */
export interface ExplorerViolationRow {
  id: number;
  task_id: string;
  job_id: string;
  rule_code: string;
  rule_name: string | null;
  severity: string | null;
  severity_level: string | null;
  line_no: number | null;
  line_pos: number | null;
  description: string | null;
  /** Null when the caller lacks `read.sql_text` (server-side masking). */
  sql_line: string | null;
  fixable: boolean | number | null;
  is_appealed: boolean | number | null;
  support: string | null;
  created_at: string;
  product_name?: string | null;
  user_id?: string | null;
  dialect?: string | null;
  boc_batch_number?: string | null;
  job_status?: string | null;
}

export type ExplorerTasksEnvelope = ListEnvelope<ExplorerTaskRow>;

export interface ExplorerViolationsEnvelope extends ListEnvelope<ExplorerViolationRow> {
  masked: boolean;
  scanned_jobs: number;
}

export interface ExplorerSqlTemplate {
  id: string;
  title: string;
  category: string;
  description: string;
  sql: string;
  dialect: string;
}

export interface ExplorerSqlTemplatesResponse {
  items: ExplorerSqlTemplate[];
  templates: ExplorerSqlTemplate[];
  dialect: string;
  categories: string[];
}

export type ExplorerSqlValue = string | number | boolean | null;

export interface ExplorerSqlRunRequest {
  /** 1..100_000 characters. */
  sql: string;
  /** 1..500 (server clamps to READONLY_MAX_ROWS = 500). */
  max_rows?: number;
}

export interface ExplorerSqlRunResponse {
  columns: string[];
  rows: Array<Record<string, ExplorerSqlValue>>;
  row_count: number;
  truncated: boolean;
  duration_ms: number;
  dialect: string;
  max_rows: number;
  masked: boolean;
}

export interface SavedQuery {
  id: number;
  name: string;
  description: string;
  sql_text: string;
  category: string;
  created_at: string;
  updated_at: string;
}

export interface SavedQueriesResponse {
  items: SavedQuery[];
}

export interface SavedQueryCreateRequest {
  /** 1..200 characters; must be unique. */
  name: string;
  /** 1..100_000 characters; exactly one read-only statement. */
  sql_text: string;
  /** 0..500 characters. */
  description?: string;
  /** 0..50 characters (server defaults to `自定义`). */
  category?: string;
}

export interface SavedQueryCreateResponse {
  item: SavedQuery;
}

export interface DeleteSavedQueryResponse {
  ok: boolean;
}

export type ExplorerQueryHistoryStatus = 'success' | 'error' | 'blocked';

export interface ExplorerQueryHistoryItem {
  id: number;
  /** Null when the caller lacks `read.sql_text`. */
  sql_text: string | null;
  dialect: string | null;
  row_count: number;
  duration_ms: number;
  status: ExplorerQueryHistoryStatus;
  error: string | null;
  created_at: string;
}

export interface ExplorerQueryHistoryEnvelope extends ListEnvelope<ExplorerQueryHistoryItem> {
  masked: boolean;
}

/* ------------------------------------------------------------------ */
/* Query keys                                                          */
/* ------------------------------------------------------------------ */

export const explorerKeys = {
  tasks: (params: ExplorerTasksQuery) =>
    ['explorer', 'tasks', stableParamsKey(params)] as const,
  violations: (params: ExplorerViolationsQuery) =>
    ['explorer', 'violations', stableParamsKey(params)] as const,
  templates: ['explorer', 'sql', 'templates'] as const,
  saved: ['explorer', 'sql', 'saved'] as const,
  history: (params: ExplorerHistoryQuery) =>
    ['explorer', 'sql', 'history', stableParamsKey(params)] as const,
} as const;

/* ------------------------------------------------------------------ */
/* Shared query policy                                                 */
/* ------------------------------------------------------------------ */

export interface ExplorerQueryOptions {
  enabled?: boolean;
  staleTime?: number;
}

function retryPolicy(failureCount: number, error: OpsApiError): boolean {
  if (error.status >= 400 && error.status < 500) return false;
  return failureCount < 1;
}

/* ------------------------------------------------------------------ */
/* Cross-job search hooks                                              */
/* ------------------------------------------------------------------ */

export function useExplorerTasks(
  params: ExplorerTasksQuery = {},
  options: ExplorerQueryOptions = {},
) {
  return useQuery<ExplorerTasksEnvelope, OpsApiError>({
    queryKey: explorerKeys.tasks(params),
    queryFn: ({ signal }) =>
      apiGet<ExplorerTasksEnvelope>('/explorer/tasks', { query: params, signal }),
    staleTime: options.staleTime ?? 15_000,
    enabled: options.enabled ?? true,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: retryPolicy,
  });
}

export function useExplorerViolations(
  params: ExplorerViolationsQuery = {},
  options: ExplorerQueryOptions = {},
) {
  return useQuery<ExplorerViolationsEnvelope, OpsApiError>({
    queryKey: explorerKeys.violations(params),
    queryFn: ({ signal }) =>
      apiGet<ExplorerViolationsEnvelope>('/explorer/violations', {
        query: params,
        signal,
      }),
    staleTime: options.staleTime ?? 15_000,
    enabled: options.enabled ?? true,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: retryPolicy,
  });
}

/* ------------------------------------------------------------------ */
/* Templates, console, saved queries, history                          */
/* ------------------------------------------------------------------ */

export function useSqlTemplates(options: ExplorerQueryOptions = {}) {
  return useQuery<ExplorerSqlTemplatesResponse, OpsApiError>({
    queryKey: explorerKeys.templates,
    queryFn: ({ signal }) =>
      apiGet<ExplorerSqlTemplatesResponse>('/explorer/sql/templates', { signal }),
    staleTime: options.staleTime ?? 10 * 60_000,
    enabled: options.enabled ?? true,
    refetchOnWindowFocus: false,
    retry: retryPolicy,
  });
}

export function useRunSql() {
  const queryClient = useQueryClient();
  return useMutation<ExplorerSqlRunResponse, OpsApiError, ExplorerSqlRunRequest>({
    mutationFn: (body) => apiPost<ExplorerSqlRunResponse>('/explorer/sql/run', body),
    // History is written in a `finally` on the server (success AND error).
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ['explorer', 'sql', 'history'] });
    },
  });
}

export function useSavedQueries(options: ExplorerQueryOptions = {}) {
  return useQuery<SavedQueriesResponse, OpsApiError>({
    queryKey: explorerKeys.saved,
    queryFn: ({ signal }) =>
      apiGet<SavedQueriesResponse>('/explorer/sql/saved', { signal }),
    staleTime: options.staleTime ?? 30_000,
    enabled: options.enabled ?? true,
    refetchOnWindowFocus: false,
    retry: retryPolicy,
  });
}

export function useCreateSavedQuery() {
  const queryClient = useQueryClient();
  return useMutation<SavedQueryCreateResponse, OpsApiError, SavedQueryCreateRequest>({
    mutationFn: (body) =>
      apiPost<SavedQueryCreateResponse>('/explorer/sql/saved', body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['explorer', 'sql', 'saved'] });
    },
  });
}

export function useDeleteSavedQuery() {
  const queryClient = useQueryClient();
  return useMutation<DeleteSavedQueryResponse, OpsApiError, number>({
    mutationFn: (queryId) =>
      apiDelete<DeleteSavedQueryResponse>(
        `/explorer/sql/saved/${encodeURIComponent(String(queryId))}`,
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['explorer', 'sql', 'saved'] });
    },
  });
}

export function useQueryHistory(
  params: ExplorerHistoryQuery = {},
  options: ExplorerQueryOptions = {},
) {
  return useQuery<ExplorerQueryHistoryEnvelope, OpsApiError>({
    queryKey: explorerKeys.history(params),
    queryFn: ({ signal }) =>
      apiGet<ExplorerQueryHistoryEnvelope>('/explorer/sql/history', {
        query: params,
        signal,
      }),
    staleTime: options.staleTime ?? 15_000,
    enabled: options.enabled ?? true,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: retryPolicy,
  });
}

/* ------------------------------------------------------------------ */
/* CSV exports                                                         */
/* ------------------------------------------------------------------ */

/** Export ignores paging/sort — the server streams the full filtered set. */
function taskExportFilters(params: ExplorerTasksQuery): ExplorerTasksQuery {
  return {
    q: params.q,
    text: params.text,
    status: params.status,
    failure_class: params.failure_class,
    product_name: params.product_name,
    user_id: params.user_id,
    dialect: params.dialect,
    boc_batch_number: params.boc_batch_number,
    min_violations: params.min_violations,
    only_blocking: params.only_blocking,
    window_days: params.window_days,
  };
}

function violationExportFilters(
  params: ExplorerViolationsQuery,
): ExplorerViolationsQuery {
  return {
    rule_code: params.rule_code,
    severity_level: params.severity_level,
    include_appealed: params.include_appealed,
    q: params.q,
    text: params.text,
    product_name: params.product_name,
    user_id: params.user_id,
    dialect: params.dialect,
    boc_batch_number: params.boc_batch_number,
    window_days: params.window_days,
  };
}

export function downloadExplorerTasksCsv(
  params: ExplorerTasksQuery = {},
): Promise<DownloadResult> {
  return apiDownload('/explorer/tasks/export.csv', {
    query: taskExportFilters(params),
  });
}

export function downloadExplorerViolationsCsv(
  params: ExplorerViolationsQuery = {},
): Promise<DownloadResult> {
  return apiDownload('/explorer/violations/export.csv', {
    query: violationExportFilters(params),
  });
}

function fallbackCodeForStatus(status: number): string {
  if (status === 400 || status === 422) return 'VALIDATION_ERROR';
  if (status === 401) return 'AUTH_REQUIRED';
  if (status === 403) return 'FORBIDDEN';
  if (status === 429) return 'RATE_LIMITED';
  if (status === 503) return 'SOURCE_UNAVAILABLE';
  return 'INTERNAL';
}

/**
 * `POST /explorer/sql/export.csv` returns a streamed CSV blob. Mirrors
 * `apiDownload`'s result shape, CSRF handling and `OpsApiError` conversion.
 */
async function postForDownload(
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<DownloadResult> {
  const headers = new Headers({
    Accept: 'text/csv, application/octet-stream;q=0.9, */*;q=0.8',
    'Content-Type': 'application/json',
  });
  const csrf = getCsrfToken();
  if (csrf) headers.set(CSRF_HEADER, csrf);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: JSON.stringify(body),
      signal,
      cache: 'no-store',
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new OpsApiError(0, 'NETWORK_ERROR', zh.errors.NETWORK_ERROR);
  }

  if (!response.ok) {
    let code: string = fallbackCodeForStatus(response.status);
    let message: string = zh.errors.INTERNAL;
    let requestId: string | null = response.headers.get('X-Request-ID');
    const text = await response.text().catch(() => '');
    if (text) {
      let parsed: unknown = null;
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
      if (parsed && typeof parsed === 'object' && 'error' in parsed) {
        const envelope = parsed as OpsErrorBody;
        const parsedError = envelope.error;
        if (parsedError && typeof parsedError === 'object') {
          if (typeof parsedError.code === 'string') code = parsedError.code;
          if (typeof parsedError.message === 'string') message = parsedError.message;
          if (typeof parsedError.request_id === 'string' && parsedError.request_id) {
            requestId = parsedError.request_id;
          }
        }
      } else {
        message = text.slice(0, 300);
      }
    }
    if (response.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    }
    throw new OpsApiError(response.status, code, message, { requestId });
  }

  const blob = await response.blob();
  return {
    blob,
    filename: filenameFromDisposition(response.headers.get('Content-Disposition')),
    masked: response.headers.get('X-Ops-Masked') === 'true',
    contentType: response.headers.get('Content-Type'),
  };
}

export function downloadExplorerSqlCsv(
  sql: string,
  signal?: AbortSignal,
): Promise<DownloadResult> {
  return postForDownload('/explorer/sql/export.csv', { sql }, signal);
}
