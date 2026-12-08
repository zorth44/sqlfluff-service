import {
  createContext,
  createElement,
  useCallback,
  useContext,
  useMemo,
  type ReactNode,
} from 'react';
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query';
import { apiDelete, apiDownload, apiGet, apiPatch, apiPost, apiPut, OpsApiError } from './client';
import type { DownloadResult } from './client';
import { queryKeys } from './keys';
import { useLocalStorageState } from '@/lib/hooks';
import type {
  AnalyticsRulesQuery,
  AnalyticsRulesResponse,
  ApiTier,
  AuditEntry,
  AuditQuery,
  AuditVerifyResponse,
  CancelJobRequest,
  CancelJobResult,
  ClockInfo,
  CreateUserRequest,
  CursorEnvelope,
  DemoResetResponse,
  DiagnosticsQuery,
  DiffResponse,
  FailuresQuery,
  FailureItem,
  FailureSummary,
  InstanceCreateRequest,
  InstanceHealth,
  InstanceHistoryResponse,
  InstanceUpdateRequest,
  InstancesResponse,
  IntegrityResponse,
  JobDetail,
  JobStatistics,
  JobSummary,
  JobTasksQuery,
  JobTimelineResponse,
  JobViolationsQuery,
  JobsQuery,
  ListEnvelope,
  OpsMeta,
  OpsUser,
  PlaygroundRequest,
  PlaygroundResponse,
  PulseOverview,
  QueueLanesResponse,
  QueueSummary,
  QueueThroughputResponse,
  ResetPasswordResponse,
  RetryPreflightRequest,
  RetryPreflightResponse,
  RetryRequest,
  RetryResult,
  RuleDetailResponse,
  RulesGapsResponse,
  RulesResponse,
  SavedView,
  SavedViewRequest,
  SavedViewsResponse,
  ScorecardsQuery,
  ScorecardsResponse,
  SearchResponse,
  SlaQuery,
  SlaResponse,
  SlowQueryRow,
  TaskLintResultResponse,
  TaskSummary,
  TaskViolationsQuery,
  ThresholdsResponse,
  TrendsQuery,
  TrendsResponse,
  UpdateUserRequest,
  UpstreamCallRow,
  UsersQuery,
  ViolationItem,
  WorkerDetailResponse,
  WorkerInfo,
  WorkersResponse,
} from './types';

/* ------------------------------------------------------------------ */
/* Live pause context                                                  */
/* ------------------------------------------------------------------ */

export const LIVE_PAUSE_STORAGE_KEY = 'ops.live.paused';

interface LiveContextValue {
  paused: boolean;
  setPaused: (paused: boolean) => void;
  togglePaused: () => void;
}

const LiveContext = createContext<LiveContextValue | null>(null);

/** Global live-pause. Persisted so a reload keeps the operator's choice. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const [paused, setPausedState] = useLocalStorageState<boolean>(LIVE_PAUSE_STORAGE_KEY, false);

  const setPaused = useCallback(
    (next: boolean) => {
      setPausedState(next);
    },
    [setPausedState],
  );
  const togglePaused = useCallback(() => {
    setPausedState((prev) => !prev);
  }, [setPausedState]);

  const value = useMemo<LiveContextValue>(
    () => ({ paused, setPaused, togglePaused }),
    [paused, setPaused, togglePaused],
  );

  return createElement(LiveContext.Provider, { value }, children);
}

export function useLivePause(): LiveContextValue {
  const context = useContext(LiveContext);
  if (!context) throw new Error('useLivePause must be used inside LiveProvider');
  return context;
}

/* ------------------------------------------------------------------ */
/* Polling policy                                                      */
/* ------------------------------------------------------------------ */

const TIER_INTERVALS: Record<ApiTier, number | false> = {
  T0: 10_000,
  T1: 30_000,
  T2: 300_000,
  T3: false,
};

const TIER_STALE_TIMES: Record<ApiTier, number> = {
  T0: 4_000,
  T1: 15_000,
  T2: 300_000,
  T3: 300_000,
};

/** Poll interval for a tier, or false when live refresh is paused. */
export function useTierInterval(tier: ApiTier): number | false {
  const { paused } = useLivePause();
  return paused ? false : TIER_INTERVALS[tier];
}

export interface OpsQueryOptions {
  tier?: ApiTier;
  enabled?: boolean;
  staleTime?: number;
  refetchOnMount?: boolean | 'always';
}

/** Shared query factory: credentials, tier polling, error retry policy. */
export function useOpsQuery<T>(
  queryKey: QueryKey,
  path: string,
  query?: object,
  options: OpsQueryOptions = {},
) {
  const tier = options.tier ?? 'T3';
  const refetchInterval = useTierInterval(tier);
  return useQuery<T, OpsApiError>({
    queryKey,
    queryFn: ({ signal }) => apiGet<T>(path, { query, signal }),
    refetchInterval,
    refetchIntervalInBackground: false,
    staleTime: options.staleTime ?? TIER_STALE_TIMES[tier],
    enabled: options.enabled ?? true,
    refetchOnMount: options.refetchOnMount ?? true,
    retry: (failureCount, error) => {
      if (error instanceof OpsApiError) {
        if (error.status >= 400 && error.status < 500) return false;
        if (error.status === 0) return failureCount < 1;
      }
      return failureCount < 1;
    },
  });
}

/* ------------------------------------------------------------------ */
/* Meta                                                                */
/* ------------------------------------------------------------------ */

export function useMeta(options: { enabled?: boolean } = {}) {
  return useQuery<OpsMeta, OpsApiError>({
    queryKey: queryKeys.meta,
    queryFn: ({ signal }) => apiGet<OpsMeta>('/meta', { signal, skipAuthRedirect: true }),
    staleTime: 5 * 60_000,
    enabled: options.enabled ?? true,
    refetchOnWindowFocus: false,
    retry: 1,
  });
}

/* ------------------------------------------------------------------ */
/* Pulse, queue, workers, instances                                    */
/* ------------------------------------------------------------------ */

export function usePulseOverview(options: OpsQueryOptions = {}) {
  return useOpsQuery<PulseOverview>(
    queryKeys.pulse.overview,
    '/pulse/overview',
    undefined,
    { tier: 'T0', ...options },
  );
}

export function useQueueSummary(options: OpsQueryOptions = {}) {
  return useOpsQuery<QueueSummary>(queryKeys.queue.summary, '/queue/summary', undefined, {
    tier: 'T0',
    ...options,
  });
}

export function useQueueLanes(options: OpsQueryOptions = {}) {
  return useOpsQuery<QueueLanesResponse>(queryKeys.queue.lanes, '/queue/lanes', undefined, {
    tier: 'T0',
    ...options,
  });
}

export function useQueueThroughput(window = '60m', options: OpsQueryOptions = {}) {
  return useOpsQuery<QueueThroughputResponse>(
    queryKeys.queue.throughput(window),
    '/queue/throughput',
    { window },
    { tier: 'T1', ...options },
  );
}

export function useWorkers(options: OpsQueryOptions = {}) {
  return useOpsQuery<WorkersResponse>(queryKeys.workers.list, '/workers', undefined, {
    tier: 'T0',
    ...options,
  });
}

export function useWorker(workerId: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<WorkerDetailResponse>(
    queryKeys.workers.detail(workerId ?? ''),
    `/workers/${encodeURIComponent(workerId ?? '')}`,
    undefined,
    { tier: 'T0', enabled: Boolean(workerId), ...options },
  );
}

export function useInstances(options: OpsQueryOptions = {}) {
  return useOpsQuery<InstancesResponse>(queryKeys.instances.list, '/instances', undefined, {
    tier: 'T1',
    ...options,
  });
}

export function useInstance(targetId: number | string, options: OpsQueryOptions = {}) {
  return useOpsQuery<InstanceHealth>(
    queryKeys.instances.detail(targetId),
    `/instances/${encodeURIComponent(String(targetId))}`,
    undefined,
    { tier: 'T1', enabled: Boolean(targetId), ...options },
  );
}

export function useInstanceHistory(
  targetId: number | string,
  window = '24h',
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<InstanceHistoryResponse>(
    queryKeys.instances.history(targetId, window),
    `/instances/${encodeURIComponent(String(targetId))}/history`,
    { window },
    { tier: 'T1', enabled: Boolean(targetId), ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Jobs, tasks, violations                                             */
/* ------------------------------------------------------------------ */

export function useJobs(params: JobsQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<JobSummary>>(
    queryKeys.jobs.list(params),
    '/jobs',
    params,
    { tier: 'T1', ...options },
  );
}

export function useJob(jobId: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<JobDetail>(
    queryKeys.jobs.detail(jobId ?? ''),
    `/jobs/${encodeURIComponent(jobId ?? '')}`,
    undefined,
    { tier: 'T0', enabled: Boolean(jobId), ...options },
  );
}

export function useJobTasks(
  jobId: string | null | undefined,
  params: JobTasksQuery = {},
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<CursorEnvelope<TaskSummary>>(
    queryKeys.jobs.tasks(jobId ?? '', params),
    `/jobs/${encodeURIComponent(jobId ?? '')}/tasks`,
    params,
    { tier: 'T0', enabled: Boolean(jobId), ...options },
  );
}

export function useJobTimeline(jobId: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<JobTimelineResponse>(
    queryKeys.jobs.timeline(jobId ?? ''),
    `/jobs/${encodeURIComponent(jobId ?? '')}/timeline`,
    undefined,
    { tier: 'T1', enabled: Boolean(jobId), ...options },
  );
}

export function useJobStatistics(jobId: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<JobStatistics>(
    queryKeys.jobs.statistics(jobId ?? ''),
    `/jobs/${encodeURIComponent(jobId ?? '')}/statistics`,
    undefined,
    { tier: 'T1', enabled: Boolean(jobId), ...options },
  );
}

export function useJobViolations(
  jobId: string | null | undefined,
  params: JobViolationsQuery = {},
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<CursorEnvelope<ViolationItem>>(
    queryKeys.jobs.violations(jobId ?? '', params),
    `/jobs/${encodeURIComponent(jobId ?? '')}/violations`,
    params,
    { tier: 'T0', enabled: Boolean(jobId), ...options },
  );
}

export function useJobDiff(
  jobId: string | null | undefined,
  against: string | null | undefined,
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<DiffResponse>(
    queryKeys.jobs.diff(jobId ?? '', against ?? ''),
    `/jobs/${encodeURIComponent(jobId ?? '')}/diff`,
    { against },
    { tier: 'T3', enabled: Boolean(jobId && against), ...options },
  );
}

export function useTask(taskId: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<TaskSummary>(
    queryKeys.tasks.detail(taskId ?? ''),
    `/tasks/${encodeURIComponent(taskId ?? '')}`,
    undefined,
    { tier: 'T0', enabled: Boolean(taskId), ...options },
  );
}

export function useTaskViolations(
  taskId: string | null | undefined,
  params: TaskViolationsQuery = {},
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<CursorEnvelope<ViolationItem>>(
    queryKeys.tasks.violations(taskId ?? '', params),
    `/tasks/${encodeURIComponent(taskId ?? '')}/violations`,
    params,
    { tier: 'T0', enabled: Boolean(taskId), ...options },
  );
}

export function useTaskLintResult(
  taskId: string | null | undefined,
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<TaskLintResultResponse>(
    queryKeys.tasks.lintResult(taskId ?? ''),
    `/tasks/${encodeURIComponent(taskId ?? '')}/result/lint`,
    undefined,
    { tier: 'T3', enabled: Boolean(taskId), ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Failures and mutations                                              */
/* ------------------------------------------------------------------ */

export function useFailures(params: FailuresQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<FailureItem>>(
    queryKeys.failures.list(params),
    '/failures',
    params,
    { tier: 'T1', ...options },
  );
}

export function useFailureSummary(window = '7d', options: OpsQueryOptions = {}) {
  return useOpsQuery<FailureSummary>(
    queryKeys.failures.summary(window),
    '/failures/summary',
    { window },
    { tier: 'T2', ...options },
  );
}

function invalidateAfterMutation(queryClient: QueryClient): void {
  const prefixes: QueryKey[] = [
    ['jobs'],
    ['job'],
    ['task'],
    ['failures'],
    ['audit'],
    ['pulse'],
    ['queue'],
    ['workers'],
    ['worker'],
    ['search'],
    ['integrity'],
  ];
  for (const queryKey of prefixes) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export function useRetryPreflight() {
  return useMutation<RetryPreflightResponse, OpsApiError, RetryPreflightRequest>({
    mutationFn: (body) => apiPost<RetryPreflightResponse>('/failures/retry/preflight', body),
  });
}

export function useRetryFailures() {
  const queryClient = useQueryClient();
  return useMutation<RetryResult, OpsApiError, RetryRequest>({
    mutationFn: (body) => apiPost<RetryResult>('/failures/retry', body),
    onSuccess: () => invalidateAfterMutation(queryClient),
  });
}

export interface CancelJobVariables {
  jobId: string;
  body: CancelJobRequest;
}

export function useCancelJob() {
  const queryClient = useQueryClient();
  return useMutation<CancelJobResult, OpsApiError, CancelJobVariables>({
    mutationFn: ({ jobId, body }) =>
      apiPost<CancelJobResult>(`/jobs/${encodeURIComponent(jobId)}/cancel`, body),
    onSuccess: () => invalidateAfterMutation(queryClient),
  });
}

/* ------------------------------------------------------------------ */
/* Analytics                                                           */
/* ------------------------------------------------------------------ */

export function useAnalyticsTrends(params: TrendsQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<TrendsResponse>(
    queryKeys.analytics.trends(params),
    '/analytics/trends',
    params,
    { tier: 'T2', ...options },
  );
}

export function useScorecards(params: ScorecardsQuery, options: OpsQueryOptions = {}) {
  return useOpsQuery<ScorecardsResponse>(
    queryKeys.analytics.scorecards(params),
    '/analytics/scorecards',
    params,
    { tier: 'T2', ...options },
  );
}

export function useSla(params: SlaQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<SlaResponse>(queryKeys.analytics.sla(params), '/analytics/sla', params, {
    tier: 'T2',
    ...options,
  });
}

export function useAnalyticsRules(
  params: AnalyticsRulesQuery = {},
  options: OpsQueryOptions = {},
) {
  return useOpsQuery<AnalyticsRulesResponse>(
    queryKeys.analytics.rules(params),
    '/analytics/rules',
    params,
    { tier: 'T2', ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Rules                                                               */
/* ------------------------------------------------------------------ */

export function useRules(options: OpsQueryOptions = {}) {
  return useOpsQuery<RulesResponse>(queryKeys.rules.list, '/rules', undefined, {
    tier: 'T3',
    staleTime: 10 * 60_000,
    ...options,
  });
}

export function useRulesGaps(window = '7d', options: OpsQueryOptions = {}) {
  return useOpsQuery<RulesGapsResponse>(
    queryKeys.rules.gaps(window),
    '/rules/gaps',
    { window },
    { tier: 'T2', ...options },
  );
}

export function useRuleDetail(ruleCode: string | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<RuleDetailResponse>(
    queryKeys.rules.detail(ruleCode ?? ''),
    `/rules/${encodeURIComponent(ruleCode ?? '')}`,
    undefined,
    { tier: 'T3', enabled: Boolean(ruleCode), ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Integrity and clocks                                                */
/* ------------------------------------------------------------------ */

export function useIntegrity(options: OpsQueryOptions = {}) {
  return useOpsQuery<IntegrityResponse>(queryKeys.integrity.latest, '/integrity', undefined, {
    tier: 'T3',
    staleTime: 300_000,
    ...options,
  });
}

export function useIntegrityClock(options: OpsQueryOptions = {}) {
  return useOpsQuery<ClockInfo>(queryKeys.integrity.clock, '/integrity/clock', undefined, {
    tier: 'T0',
    ...options,
  });
}

export function useRunIntegrity() {
  const queryClient = useQueryClient();
  return useMutation<IntegrityResponse, OpsApiError, void>({
    mutationFn: () => apiPost<IntegrityResponse>('/integrity/run'),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['integrity'] });
    },
  });
}

/* ------------------------------------------------------------------ */
/* Audit and diagnostics                                               */
/* ------------------------------------------------------------------ */

export function useAudit(params: AuditQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<AuditEntry>>(queryKeys.audit.list(params), '/audit', params, {
    tier: 'T1',
    ...options,
  });
}

export function useAuditEntry(id: number | null | undefined, options: OpsQueryOptions = {}) {
  return useOpsQuery<AuditEntry>(
    queryKeys.audit.detail(id ?? 0),
    `/audit/${id ?? 0}`,
    undefined,
    { tier: 'T3', enabled: typeof id === 'number' && Number.isFinite(id), ...options },
  );
}

export function useVerifyAudit(enabled = true) {
  return useOpsQuery<AuditVerifyResponse>(queryKeys.audit.verify, '/audit/verify', undefined, {
    tier: 'T3',
    staleTime: 300_000,
    enabled,
  });
}

export function useAuthActivity(params: AuditQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<AuditEntry>>(
    queryKeys.auth.activity(params),
    '/auth/activity',
    params,
    { tier: 'T1', ...options },
  );
}

export function useSlowQueries(params: DiagnosticsQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<SlowQueryRow>>(
    queryKeys.diagnostics.slowQueries(params),
    '/diagnostics/slow-queries',
    params,
    { tier: 'T1', ...options },
  );
}

export function useUpstreamCalls(params: DiagnosticsQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<UpstreamCallRow>>(
    queryKeys.diagnostics.upstreamCalls(params),
    '/diagnostics/upstream-calls',
    params,
    { tier: 'T1', ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Search                                                              */
/* ------------------------------------------------------------------ */

export function useSearch(rawQuery: string) {
  const query = rawQuery.trim();
  return useQuery<SearchResponse, OpsApiError>({
    queryKey: queryKeys.search(query),
    queryFn: ({ signal }) => apiGet<SearchResponse>('/search', { query: { q: query }, signal }),
    enabled: query.length >= 2,
    staleTime: 5_000,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
    retry: false,
  });
}

/* ------------------------------------------------------------------ */
/* Saved views                                                         */
/* ------------------------------------------------------------------ */

export function useSavedViews(module: string, options: OpsQueryOptions = {}) {
  return useOpsQuery<SavedViewsResponse>(
    queryKeys.views.list(module),
    '/views',
    { module },
    { tier: 'T1', ...options },
  );
}

export function useCreateSavedView() {
  const queryClient = useQueryClient();
  return useMutation<SavedView, OpsApiError, SavedViewRequest>({
    mutationFn: (body) => apiPost<SavedView>('/views', body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['views'] });
    },
  });
}

export interface UpdateSavedViewVariables {
  id: number;
  body: Partial<SavedViewRequest>;
}

export function useUpdateSavedView() {
  const queryClient = useQueryClient();
  return useMutation<SavedView, OpsApiError, UpdateSavedViewVariables>({
    mutationFn: ({ id, body }) => apiPatch<SavedView>(`/views/${id}`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['views'] });
    },
  });
}

export function useDeleteSavedView() {
  const queryClient = useQueryClient();
  return useMutation<{ ok: boolean }, OpsApiError, number>({
    mutationFn: (id) => apiDelete<{ ok: boolean }>(`/views/${id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['views'] });
    },
  });
}

/* ------------------------------------------------------------------ */
/* Settings, users, instances, demo, playground                        */
/* ------------------------------------------------------------------ */

export function useThresholds(options: OpsQueryOptions = {}) {
  return useOpsQuery<ThresholdsResponse>(
    queryKeys.settings.thresholds,
    '/settings/thresholds',
    undefined,
    { tier: 'T1', ...options },
  );
}

export function useUpdateThresholds() {
  const queryClient = useQueryClient();
  return useMutation<ThresholdsResponse, OpsApiError, Record<string, unknown>>({
    mutationFn: (thresholds) =>
      apiPut<ThresholdsResponse>('/settings/thresholds', { thresholds }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['settings'] });
    },
  });
}

export function useUsers(params: UsersQuery = {}, options: OpsQueryOptions = {}) {
  return useOpsQuery<ListEnvelope<OpsUser>>(
    queryKeys.users.list(params),
    '/users',
    params,
    { tier: 'T3', ...options },
  );
}

export function useCreateUser() {
  const queryClient = useQueryClient();
  return useMutation<OpsUser, OpsApiError, CreateUserRequest>({
    mutationFn: (body) => apiPost<OpsUser>('/users', body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['users'] });
    },
  });
}

export interface UpdateUserVariables {
  id: number;
  body: UpdateUserRequest;
}

export function useUpdateUser() {
  const queryClient = useQueryClient();
  return useMutation<OpsUser, OpsApiError, UpdateUserVariables>({
    mutationFn: ({ id, body }) => apiPatch<OpsUser>(`/users/${id}`, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['users'] });
    },
  });
}

export function useDeleteUser() {
  const queryClient = useQueryClient();
  return useMutation<{ ok: boolean }, OpsApiError, number>({
    mutationFn: (id) => apiDelete<{ ok: boolean }>(`/users/${id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['users'] });
    },
  });
}

export function useResetUserPassword() {
  return useMutation<ResetPasswordResponse, OpsApiError, number>({
    mutationFn: (id) => apiPost<ResetPasswordResponse>(`/users/${id}/reset-password`),
  });
}

function invalidateInstances(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: ['instances'] });
  void queryClient.invalidateQueries({ queryKey: ['instance'] });
  void queryClient.invalidateQueries({ queryKey: ['pulse'] });
}

export function useCreateInstance() {
  const queryClient = useQueryClient();
  return useMutation<InstanceHealth, OpsApiError, InstanceCreateRequest>({
    mutationFn: (body) => apiPost<InstanceHealth>('/instances', body),
    onSuccess: () => invalidateInstances(queryClient),
  });
}

export interface UpdateInstanceVariables {
  id: number;
  body: InstanceUpdateRequest;
}

export function useUpdateInstance() {
  const queryClient = useQueryClient();
  return useMutation<InstanceHealth, OpsApiError, UpdateInstanceVariables>({
    mutationFn: ({ id, body }) => apiPatch<InstanceHealth>(`/instances/${id}`, body),
    onSuccess: () => invalidateInstances(queryClient),
  });
}

export function useDeleteInstance() {
  const queryClient = useQueryClient();
  return useMutation<{ ok: boolean }, OpsApiError, number>({
    mutationFn: (id) => apiDelete<{ ok: boolean }>(`/instances/${id}`),
    onSuccess: () => invalidateInstances(queryClient),
  });
}

export function useCheckInstance() {
  const queryClient = useQueryClient();
  return useMutation<InstanceHealth, OpsApiError, number>({
    mutationFn: (id) => apiPost<InstanceHealth>(`/instances/${id}/check`),
    onSuccess: () => invalidateInstances(queryClient),
  });
}

export function usePlaygroundCheck() {
  return useMutation<PlaygroundResponse, OpsApiError, PlaygroundRequest>({
    mutationFn: (body) => apiPost<PlaygroundResponse>('/playground/check', body),
  });
}

export function useDemoReset() {
  const queryClient = useQueryClient();
  return useMutation<DemoResetResponse, OpsApiError, void>({
    mutationFn: () => apiPost<DemoResetResponse>('/demo/reset'),
    onSuccess: () => {
      queryClient.clear();
    },
  });
}

/* ------------------------------------------------------------------ */
/* Export helpers (streamed downloads, never JSON)                     */
/* ------------------------------------------------------------------ */

export function downloadJobsCsv(params: JobsQuery): Promise<DownloadResult> {
  return apiDownload('/jobs/export.csv', { query: params });
}

export function downloadJobCsv(jobId: string): Promise<DownloadResult> {
  return apiDownload(`/jobs/${encodeURIComponent(jobId)}/export.csv`);
}

export function downloadJobHtml(jobId: string): Promise<DownloadResult> {
  return apiDownload(`/jobs/${encodeURIComponent(jobId)}/export.html`, {
    accept: 'text/html',
  });
}

export function downloadAuditCsv(params: AuditQuery = {}): Promise<DownloadResult> {
  return apiDownload('/audit/export.csv', { query: params });
}

export function downloadAnalyticsCsv(params: TrendsQuery = {}): Promise<DownloadResult> {
  return apiDownload('/analytics/export.csv', { query: params });
}

export function saveDownload(result: DownloadResult, fallbackName: string): void {
  const name = result.filename ?? fallbackName;
  const url = URL.createObjectURL(result.blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

/* Convenience type re-export for consumers of these hooks. */
export type { WorkerInfo, TaskSummary, JobSummary, AuditEntry };
