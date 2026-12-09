/**
 * BFF contract types — mirrors architecture spec §4.
 * The server uses snake_case everywhere; the frontend preserves it verbatim.
 */

import type { SeverityCode } from '@/lib/severity';

export type IsoDateTime = string;

/* ------------------------------------------------------------------ */
/* Enums (values are never translated)                                 */
/* ------------------------------------------------------------------ */

export const JOB_STATUSES = [
  'ACCEPTED',
  'EXPANDING',
  'PROCESSING',
  'COMPLETED',
  'PARTIALLY_COMPLETED',
  'FAILED',
] as const;
export type JobStatus = (typeof JOB_STATUSES)[number];

export const TASK_STATUSES = ['PENDING', 'IN_PROGRESS', 'SUCCESS', 'FAILURE'] as const;
export type TaskStatus = (typeof TASK_STATUSES)[number];

export const SUBMISSION_TYPES = ['SINGLE_FILE', 'ZIP_ARCHIVE'] as const;
export type SubmissionType = (typeof SUBMISSION_TYPES)[number];

export const FAILURE_CLASSES = [
  'PERMANENT',
  'LEASE_LOST',
  'TIMEOUT',
  'CANCELLED',
  'SKIPPED_INVALID_SQL',
  'INFRA',
  'UNKNOWN',
] as const;
export type FailureClass = (typeof FAILURE_CLASSES)[number];

export type Role = 'viewer' | 'operator' | 'admin';

export type Permission =
  | 'read.core'
  | 'read.sql_text'
  | 'mutate.job'
  | 'mutate.task'
  | 'tools.playground'
  | 'admin.instances'
  | 'admin.users'
  | 'admin.audit'
  | 'admin.diagnostics'
  | 'admin.settings';

export type WorkerState = 'active' | 'silent' | 'dead' | 'stopped';

export type InstanceStatus = 'healthy' | 'warning' | 'unhealthy' | 'unreachable';

export type AuthMode = 'local' | 'proxy' | 'none';

export type ApiTier = 'T0' | 'T1' | 'T2' | 'T3';

export type AuditResult = 'success' | 'partial' | 'failure' | 'blocked' | 'error';

export type VerifyVerdict = 'ok' | 'skew_detected' | 'unknown';

export type DiffVerdict = 'regression' | 'improvement' | 'neutral';

export type AnalyticsWindow = '7d' | '14d' | '30d' | '90d';

export type ScorecardDim = 'product' | 'user' | 'dialect';

export type SlaGroup = 'overall' | 'dialect' | 'product' | 'day';

/* ------------------------------------------------------------------ */
/* Envelopes                                                           */
/* ------------------------------------------------------------------ */

export interface Freshness {
  tier: ApiTier;
  lag_seconds: number;
  as_of: IsoDateTime;
}

export interface ListEnvelope<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
  has_next: boolean;
  as_of: IsoDateTime;
  freshness: Freshness;
  degraded: boolean;
}

export interface CursorEnvelope<T> {
  items: T[];
  next_cursor: string | null;
  has_next: boolean;
  as_of: IsoDateTime;
  freshness: Freshness;
  degraded: boolean;
  masked?: boolean;
}

export type OpsErrorCode =
  | 'AUTH_REQUIRED'
  | 'AUTH_INVALID'
  | 'FORBIDDEN'
  | 'CSRF_INVALID'
  | 'RATE_LIMITED'
  | 'VALIDATION_ERROR'
  | 'NOT_FOUND'
  | 'MUTATIONS_DISABLED'
  | 'CONFLICT_STATE_CHANGED'
  | 'IDEMPOTENCY_REPLAY'
  | 'SOURCE_UNAVAILABLE'
  | 'SOURCE_TIMEOUT'
  | 'SOURCE_BUDGET_EXCEEDED'
  | 'DEGRADED_READ_MODEL_ONLY'
  | 'UPSTREAM_UNREACHABLE'
  | 'UPSTREAM_TIMEOUT'
  | 'UPSTREAM_ERROR'
  | 'UPSTREAM_BAD_RESPONSE'
  | 'EXPORT_GENERATION_FAILED'
  | 'EXPORT_TOO_LARGE'
  | 'TARGET_BLOCKED'
  | 'PLAYGROUND_BUSY'
  | 'INTERNAL';

export interface OpsErrorBody {
  error: {
    code: OpsErrorCode | string;
    message: string;
    request_id: string;
    details?: Record<string, unknown> | null;
  };
}

/* ------------------------------------------------------------------ */
/* Meta and auth                                                       */
/* ------------------------------------------------------------------ */

export interface OpsMeta {
  version: string;
  api_version: string;
  title: string;
  demo_mode: boolean;
  auth_mode: AuthMode;
  mutations_enabled: boolean;
  playground_enabled: boolean;
  insecure_mode: boolean;
  /** Mirrors the BFF `source_repo is not None` flag (dynamic datasource). */
  source_configured: boolean;
  source_available: boolean;
  source_error: string | null;
  ui?: Record<string, unknown>;
}

export interface OpsUser {
  id: number;
  username: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  must_change_password: boolean;
  auth_source: 'local' | 'proxy';
  created_at?: IsoDateTime;
  updated_at?: IsoDateTime;
  last_login_at?: IsoDateTime | null;
}

export interface AuthSession {
  user: OpsUser;
  csrf_token: string;
  auth_mode: AuthMode;
  warning: string | null;
  permissions?: Permission[];
}

export interface LoginRequest {
  username: string;
  password: string;
}

export interface PasswordChangeRequest {
  current_password: string;
  new_password: string;
}

/* ------------------------------------------------------------------ */
/* Core DTOs (§4.4)                                                    */
/* ------------------------------------------------------------------ */

export interface TaskCounts {
  total: number;
  pending: number;
  in_progress: number;
  success: number;
  failure: number;
  skipped_invalid: number;
  clean: number;
}

export interface SeverityCounts {
  info: number;
  minor: number;
  major: number;
  blocker: number;
  critical: number;
  unknown: number;
  blocking: number;
  appealed: number;
  unmapped: number;
}

export interface StuckInfo {
  kind:
    | 'expansion_lease_expired'
    | 'expansion_lease_null'
    | 'finalizing'
    | 'accepted_too_long';
  since: IsoDateTime | null;
  detail: string;
}

export interface JobSummary {
  job_id: string;
  status: JobStatus;
  submission_type: SubmissionType;
  dialect: string;
  user_id: string;
  product_name: string;
  boc_batch_number: string | null;
  boc_task_number: string | null;
  src_created_at: IsoDateTime;
  src_updated_at: IsoDateTime;
  created_age_s: number;
  tasks: TaskCounts;
  severity: SeverityCounts;
  sql_lines: number;
  files_with_violations: number;
  failure_class: FailureClass | string | null;
  cancelled: boolean;
  is_terminal: boolean;
  finalizing: boolean;
  finalizing_for_s: number | null;
  stuck: StuckInfo | null;
}

export type TimelinePhaseName =
  | 'ACCEPTED'
  | 'EXPANDING'
  | 'PROCESSING'
  | 'FINALIZING'
  | 'TERMINAL';

export interface TimelinePhase {
  phase: TimelinePhaseName;
  started_at: IsoDateTime | null;
  ended_at: IsoDateTime | null;
  duration_ms: number | null;
  inferred: boolean;
}

export interface ExpansionInfo {
  lease_expires_at: IsoDateTime | null;
  started_at: IsoDateTime | null;
  lease_remaining_s: number | null;
  expired: boolean;
  null_lease: boolean;
}

export interface JobDetail {
  job: JobSummary;
  source_path: string;
  rules: string[] | null;
  error_message: string | null;
  expansion: ExpansionInfo;
  timeline: TimelinePhase[];
  freshness: Freshness;
}

export interface TaskSummary {
  task_id: string;
  job_id: string;
  status: TaskStatus;
  file_name: string | null;
  sql_lines: number | null;
  total_violations: number | null;
  severity: SeverityCounts | null;
  attempt_count: number;
  retry_count: number;
  failure_class: FailureClass | string | null;
  error_message: string | null;
  last_error: string | null;
  src_created_at: IsoDateTime;
  started_at: IsoDateTime | null;
  finished_at: IsoDateTime | null;
  src_updated_at: IsoDateTime | null;
  queue_wait_ms: number | null;
  processing_ms: number | null;
  worker_id: string | null;
  lease_remaining_s: number | null;
  next_attempt_in_s: number | null;
}

export interface ViolationItem {
  violation_id: number;
  task_id: string;
  rule_code: string;
  rule_name: string | null;
  severity: string | null;
  severity_level: string | null;
  line_no: number | null;
  line_pos: number | null;
  description: string | null;
  sql_line: string | null;
  fixable: boolean;
  is_appealed: boolean;
  support: string | null;
  /** Viewer projection flag added by the BFF (I5). */
  masked?: boolean;
}

export interface TaskRef {
  task_id: string;
  job_id: string;
  status: TaskStatus;
  file_name?: string | null;
  worker_id?: string | null;
  claimed_at?: IsoDateTime | null;
  lease_remaining_s?: number | null;
}

export interface WorkerInfo {
  worker_id: string;
  hostname: string;
  pid: number;
  status: string;
  state: WorkerState;
  heartbeat_age_s: number;
  current_task_count: number;
  tasks: TaskRef[];
  version: string | null;
}

export interface QueueSummary {
  as_of: IsoDateTime;
  db_now: IsoDateTime;
  pending_total: number;
  claimable: number;
  backoff: number;
  running: number;
  expired_lease: number;
  null_lease: number;
  oldest_pending_created_at: IsoDateTime | null;
  oldest_pending_age_s: number | null;
  claim_rate_60s: number;
  degraded: boolean;
}

export interface KnownIssue {
  check: string;
  note: string;
}

export interface InstanceHealth {
  target_id: number;
  name: string;
  base_url: string;
  enabled: boolean;
  reachable: boolean;
  http_status: number | null;
  response_ms: number | null;
  overall_status: InstanceStatus;
  service_version: string | null;
  environment: string | null;
  checks: Record<string, unknown>;
  known_issues: KnownIssue[];
  checked_at: IsoDateTime;
  error: string | null;
}

/* ------------------------------------------------------------------ */
/* Pulse                                                               */
/* ------------------------------------------------------------------ */

export interface WorkerPulse {
  active: number;
  silent: number;
  dead: number;
  stopped?: number;
  total?: number;
}

export interface InstancePulse {
  target_id: number;
  name: string;
  overall_status: InstanceStatus;
  response_ms: number | null;
}

export type AlertSeverity = SeverityCode | 'ok' | 'warn' | 'info';

export interface AlertItem {
  id: string;
  severity: AlertSeverity;
  title: string;
  detail?: string | null;
  at?: IsoDateTime | null;
  href?: string | null;
}

export interface KpiMetric {
  value: number | null;
  delta_pct?: number | null;
  spark?: number[];
  as_of?: IsoDateTime;
}

export interface PulseKpis {
  jobs_open?: KpiMetric;
  tasks_pending?: KpiMetric;
  failure_rate?: KpiMetric;
  blocking?: KpiMetric;
  clean_rate?: KpiMetric;
  queue_wait_p95_ms?: KpiMetric;
}

export interface TrendPoint {
  day: string;
  jobs: number;
  tasks: number;
  violations: number;
  blocking: number;
  unmapped: number;
  clean_files: number;
  failure_rate: number;
  clean_rate: number;
}

export interface PulseOverview {
  as_of: IsoDateTime;
  freshness: Freshness;
  degraded: boolean;
  queue: QueueSummary;
  workers: WorkerPulse;
  instances: InstancePulse[];
  alerts: AlertItem[];
  kpis?: PulseKpis;
  trends?: TrendPoint[];
}

/* ------------------------------------------------------------------ */
/* Queue, workers, instances                                           */
/* ------------------------------------------------------------------ */

export type LaneId = 'claimable' | 'backoff' | 'running' | 'expired_lease' | 'null_lease';

export interface QueueLaneSample {
  task_id: string;
  job_id: string;
  file_name: string | null;
  status: TaskStatus;
  created_age_s?: number | null;
  queue_wait_ms?: number | null;
  next_attempt_in_s?: number | null;
  lease_remaining_s?: number | null;
  worker_id?: string | null;
}

export interface QueueLane {
  id: LaneId;
  count: number;
  p50_age_s: number | null;
  p95_age_s: number | null;
  claim_rate_60s?: number | null;
  /** Optional 60 s claim-rate waveform; rendered as a crisp sparkline when present. */
  claim_rate_pulse_60s?: number[] | null;
  samples: QueueLaneSample[];
}

export interface QueueLanesResponse {
  as_of: IsoDateTime;
  db_now: IsoDateTime;
  freshness: Freshness;
  lanes: QueueLane[];
}

export interface QueueThroughputRow {
  worker_id: string;
  completed: number;
  failed: number;
  points?: Array<{ minute: string; completed: number; failed: number }>;
}

export interface QueueThroughputResponse {
  window_seconds: number;
  rows: QueueThroughputRow[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface WorkersResponse {
  items: WorkerInfo[];
  as_of: IsoDateTime;
  freshness: Freshness;
  degraded: boolean;
}

export interface WorkerDetailResponse {
  worker: WorkerInfo;
  recent_tasks: TaskSummary[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface InstancesResponse {
  items: InstanceHealth[];
  as_of: IsoDateTime;
  freshness: Freshness;
  degraded: boolean;
}

export interface HealthSnapshot {
  id?: number;
  checked_at: IsoDateTime;
  http_status: number | null;
  response_ms: number | null;
  overall_status: InstanceStatus;
  service_version: string | null;
  checks: Record<string, unknown>;
  error: string | null;
}

export interface InstanceHistoryResponse {
  items: HealthSnapshot[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

/* ------------------------------------------------------------------ */
/* Jobs, tasks, violations                                             */
/* ------------------------------------------------------------------ */

export type JobSort =
  | 'created_at'
  | 'updated_at'
  | 'blocking'
  | 'violations'
  | 'tasks'
  | 'failure_rate';

export interface JobsQuery {
  status?: JobStatus[];
  submission_type?: SubmissionType;
  dialect?: string;
  product_name?: string;
  user_id?: string;
  boc_batch_number?: string;
  boc_task_number?: string;
  text?: string;
  created_from?: string;
  created_to?: string;
  only_problematic?: boolean;
  sort?: JobSort;
  order?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

export interface JobTasksQuery {
  status?: TaskStatus[];
  failure_class?: FailureClass | string;
  has_violations?: boolean;
  cursor?: string;
  page_size?: number;
}

export interface JobViolationsQuery {
  severity_level?: SeverityCode[];
  rule_code?: string;
  include_appealed?: boolean;
  cursor?: string;
  page_size?: number;
}

export interface TaskViolationsQuery {
  severity_level?: SeverityCode[];
  rule_code?: string;
  include_appealed?: boolean;
  cursor?: string;
  page_size?: number;
}

export interface JobStatistics {
  job_id: string;
  severity: SeverityCounts;
  top_rules: Array<{
    rule_code: string;
    rule_name: string | null;
    severity_level: string | null;
    hits: number;
    files: number;
    appealed_hits: number;
  }>;
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface JobTimelineResponse {
  job_id: string;
  timeline: TimelinePhase[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface CancelJobRequest {
  confirm_job_id: string;
  expected_status: JobStatus;
  operation_id: string;
}

export interface CancelJobResult {
  job_id: string;
  status: JobStatus;
  cancelled_tasks: number;
  running_tasks: number;
  audit_id: number | null;
}

/* ------------------------------------------------------------------ */
/* Failures and retry                                                  */
/* ------------------------------------------------------------------ */

export interface FailureItem {
  task_id: string;
  job_id: string;
  status: TaskStatus;
  file_name: string | null;
  failure_class: FailureClass | string | null;
  error_message: string | null;
  last_error: string | null;
  attempt_count: number;
  retry_count: number;
  src_created_at: IsoDateTime;
  finished_at: IsoDateTime | null;
  worker_id: string | null;
  product_name: string;
  user_id: string;
  dialect: string;
  retryable: boolean;
  is_skipped_invalid?: boolean;
}

export interface FailuresQuery {
  failure_class?: Array<FailureClass | string>;
  job_id?: string;
  product_name?: string;
  user_id?: string;
  dialect?: string;
  created_from?: string;
  created_to?: string;
  retryable_only?: boolean;
  page?: number;
  page_size?: number;
}

export interface TopError {
  message: string;
  count: number;
  class: FailureClass | string | null;
}

export interface FailureSummary {
  by_class: Record<string, number>;
  top_errors: TopError[];
  by_product: Array<{ product_name: string; count: number }>;
  as_of: IsoDateTime;
  freshness: Freshness;
}

export type RetryWarning =
  | 'RETRY_DELETES_VIOLATIONS'
  | 'JOB_STATUS_BECOMES_PROCESSING'
  | 'CANCELLED_TASKS_WILL_RERUN'
  | string;

export interface RetryEligibleItem {
  task_id: string;
  job_id: string;
  failure_class: FailureClass | string | null;
  attempt_count: number;
  current_status: TaskStatus;
}

export interface RetryIneligibleItem {
  task_id: string;
  reason: string;
  current_status: TaskStatus;
}

export interface RetryPreflightRequest {
  task_ids: string[];
}

export interface RetryPreflightResponse {
  requested: number;
  eligible: RetryEligibleItem[];
  ineligible: RetryIneligibleItem[];
  by_class: Record<string, number>;
  warnings: RetryWarning[];
}

export interface RetryRequest {
  task_ids: string[];
  operation_id: string;
  confirm: true;
}

export interface RetryFailedSubmission {
  task_id: string;
  reason: string;
}

export interface RetryResult {
  operation_id: string;
  submitted: string[];
  failed_submissions: RetryFailedSubmission[];
  audit_id: number | null;
  duration_ms: number;
}

/* ------------------------------------------------------------------ */
/* Diff                                                                */
/* ------------------------------------------------------------------ */

export interface DiffSeverity {
  blocker: number;
  critical: number;
  major: number;
  minor: number;
  info: number;
  unknown: number;
}

export interface RuleDiff {
  rule_code: string;
  base: number;
  target: number;
  severity_level: string | null;
  files: number;
}

export interface DiffResponse {
  base: { job_id: string; severity: DiffSeverity };
  target: { job_id: string; severity: DiffSeverity };
  delta: DiffSeverity;
  regressions: RuleDiff[];
  resolved: RuleDiff[];
  unchanged_count: number;
  verdict: DiffVerdict;
  as_of?: IsoDateTime;
  freshness?: Freshness;
}

/* ------------------------------------------------------------------ */
/* Analytics                                                           */
/* ------------------------------------------------------------------ */

export interface TrendsQuery {
  window?: AnalyticsWindow;
  product?: string;
  dialect?: string;
}

export interface TrendsResponse {
  window: AnalyticsWindow;
  points: TrendPoint[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface ScorecardsQuery {
  dim: ScorecardDim;
  window?: AnalyticsWindow;
  limit?: number;
  sort?: 'violations' | 'blocking' | 'clean_rate' | 'jobs';
}

export interface ScorecardRow {
  value: string;
  jobs: number;
  tasks: number;
  violations: number;
  blocking: number;
  clean_rate: number;
  failure_rate: number;
  trend_pct: number | null;
}

export interface ScorecardsResponse {
  dim: ScorecardDim;
  window: AnalyticsWindow;
  rows: ScorecardRow[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface SlaQuery {
  window?: AnalyticsWindow;
  group_by?: SlaGroup;
}

export interface SlaRow {
  group: string;
  n_tasks: number;
  queue_p50_ms: number | null;
  queue_p95_ms: number | null;
  proc_p50_ms: number | null;
  proc_p95_ms: number | null;
  over_30m: number;
}

export interface SlaResponse {
  window: AnalyticsWindow;
  group_by: SlaGroup;
  rows: SlaRow[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface AnalyticsRulesQuery {
  window?: AnalyticsWindow;
  product?: string;
  dialect?: string;
  limit?: number;
}

export interface RuleHotspot {
  rule_code: string;
  rule_name: string | null;
  severity_level: string | null;
  hits: number;
  files: number;
  appealed_hits: number;
  unmapped_hits: number;
}

export interface AnalyticsRulesResponse {
  window: AnalyticsWindow;
  rows: RuleHotspot[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

/* ------------------------------------------------------------------ */
/* Rules                                                               */
/* ------------------------------------------------------------------ */

export type RuleMatch = 'exact' | 'all' | 'ansi';

export interface RuleCatalogEntry {
  rule_code: string;
  rule_name: string | null;
  description?: string | null;
  severity_level: string | null;
  is_active: boolean;
  in_catalog: boolean;
  effective_dialects: string[];
  matched_by: Record<string, RuleMatch>;
  groups?: string[];
}

export interface RulesResponse {
  items: RuleCatalogEntry[];
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface RuleGap {
  rule_code: string;
  rule_name?: string | null;
  severity_level?: string | null;
  hits?: number;
  files?: number;
}

export interface RulesGapsResponse {
  window: string;
  fired_unmapped: RuleGap[];
  catalog_never_fired: RuleGap[];
  requested_never_fired: RuleGap[];
  null_severity_share: number;
  null_appealed_count: number;
  as_of: IsoDateTime;
  freshness: Freshness;
}

export interface RuleDetailResponse {
  rule: RuleCatalogEntry;
  usage: {
    window: string;
    hits: number;
    files: number;
    appealed_hits: number;
    unmapped_hits: number;
    by_day?: Array<{ day: string; hits: number }>;
  };
  as_of: IsoDateTime;
  freshness: Freshness;
}

/* ------------------------------------------------------------------ */
/* Integrity and clocks                                                */
/* ------------------------------------------------------------------ */

export type IntegrityCheckId =
  | 'stuck_expansion'
  | 'unreclaimable_task_lease'
  | 'unreclaimable_expansion_lease'
  | 'finalizing_lag'
  | 'success_without_result_path'
  | 'severity_counter_mismatch'
  | 'violation_job_mismatch';

export interface IntegritySample {
  [key: string]: unknown;
}

export interface IntegrityCheck {
  id: IntegrityCheckId | string;
  title: string;
  severity: string;
  source: 'source' | 'read_model' | string;
  count: number;
  samples: IntegritySample[];
  definition: string;
  index_note: string;
  duration_ms: number;
  truncated: boolean;
}

export interface ClockCanary {
  checked: number;
  negative_durations: number;
  detected_offset_s: number | null;
  samples: number;
}

export interface ClockInfo {
  source_session_tz: string | null;
  source_global_tz: string | null;
  db_now: IsoDateTime;
  db_utc_now: IsoDateTime;
  console_utc_now: IsoDateTime;
  drift_ms: number | null;
  verdict: VerifyVerdict;
  canary: ClockCanary;
}

export interface IntegrityResponse {
  id?: number;
  status: 'running' | 'done' | 'failed';
  started_at: IsoDateTime;
  finished_at: IsoDateTime | null;
  checks: IntegrityCheck[];
  clock?: ClockInfo | null;
  as_of: IsoDateTime;
  freshness: Freshness;
}

/* ------------------------------------------------------------------ */
/* Audit and diagnostics                                               */
/* ------------------------------------------------------------------ */

export interface AuditQuery {
  action?: string;
  actor_id?: number;
  result?: AuditResult;
  target_type?: string;
  created_from?: string;
  created_to?: string;
  page?: number;
  page_size?: number;
}

export interface AuditEntry {
  id: number;
  created_at: IsoDateTime;
  actor_id: number | null;
  actor_name: string;
  actor_role: Role | string;
  auth_mode: string;
  action: string;
  target_type: string;
  target_ids: Array<string | number>;
  params: Record<string, unknown>;
  before_state: unknown;
  result: AuditResult;
  result_detail: unknown;
  service_request_id: string | null;
  duration_ms: number | null;
  request_id: string;
  ip: string | null;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditVerifyResponse {
  ok: boolean;
  checked: number;
  broken_at: number | null;
  message: string;
}

export interface SlowQueryRow {
  id: number;
  created_at: IsoDateTime;
  tier: string;
  statement_name: string;
  duration_ms: number;
  row_count: number | null;
  endpoint: string | null;
  request_id: string;
}

export interface UpstreamCallRow {
  id: number;
  created_at: IsoDateTime;
  target_id: number | null;
  method: string;
  path: string;
  http_status: number | null;
  duration_ms: number | null;
  service_request_id: string | null;
  request_id: string;
  error: string | null;
}

export interface DiagnosticsQuery {
  page?: number;
  page_size?: number;
}

/* ------------------------------------------------------------------ */
/* Search, saved views, settings, users                                */
/* ------------------------------------------------------------------ */

export interface SearchTaskRow {
  task_id: string;
  job_id: string;
  file_name: string | null;
  status: TaskStatus;
}

export interface SearchProductRow {
  value: string;
  count: number;
}

export interface SearchResponse {
  jobs: JobSummary[];
  tasks: SearchTaskRow[];
  products: SearchProductRow[];
}

export interface SavedView {
  id: number;
  owner_id: number | null;
  module: string;
  name: string;
  query: Record<string, unknown>;
  is_shared: boolean;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface SavedViewRequest {
  module: string;
  name: string;
  query: Record<string, unknown>;
  is_shared?: boolean;
}

export interface SavedViewsResponse {
  items: SavedView[];
}

export interface ThresholdsResponse {
  thresholds: Record<string, unknown>;
  updated_by?: number | null;
  updated_at?: IsoDateTime | null;
}

export interface UsersQuery {
  page?: number;
  page_size?: number;
  role?: Role;
  is_active?: boolean;
  text?: string;
}

export interface CreateUserRequest {
  username: string;
  display_name: string;
  password: string;
  role: Role;
}

export interface UpdateUserRequest {
  display_name?: string;
  role?: Role;
  is_active?: boolean;
}

export interface ResetPasswordResponse {
  user_id: number;
  password: string;
}

/* ------------------------------------------------------------------ */
/* Playground                                                          */
/* ------------------------------------------------------------------ */

export type PlaygroundDialect = 'hive' | 'gbase8a';

export interface PlaygroundRequest {
  sql_content: string;
  dialect: PlaygroundDialect;
}

export interface PlaygroundLine {
  line_no: number;
  codes: string[];
  rules: string[];
  severity_levels: Array<string | null>;
  description_merged: string;
  parse_warning?: string;
}

export interface PlaygroundResponse {
  dialect: PlaygroundDialect;
  elapsed_ms: number;
  line_count: number;
  lines: PlaygroundLine[];
  parse_warnings: string[];
}

export interface TaskLintResultResponse {
  task_id: string;
  lines: PlaygroundLine[];
  parse_warnings: string[];
  elapsed_ms?: number;
}

/* ------------------------------------------------------------------ */
/* Instance administration                                             */
/* ------------------------------------------------------------------ */

export interface InstanceCreateRequest {
  name: string;
  base_url: string;
  enabled?: boolean;
  tls_verify?: boolean;
  ca_bundle_path?: string | null;
}

export interface InstanceUpdateRequest {
  name?: string;
  base_url?: string;
  enabled?: boolean;
  tls_verify?: boolean;
  ca_bundle_path?: string | null;
}

export interface DemoResetResponse {
  ok: boolean;
  message?: string;
}

/* ------------------------------------------------------------------ */
/* Dynamic datasources (§ datasources router)                          */
/* ------------------------------------------------------------------ */

/** Backend normalises `mariadb` to `mysql`; both are accepted on write. */
export type DatasourceDbType = 'mysql' | 'sqlite';

export type DatasourceLastStatus = 'ok' | 'error' | string;

/** API-safe datasource view (`datasource_public`); never carries secrets. */
export interface DatasourcePublic {
  id: number;
  name: string;
  db_type: string;
  host: string | null;
  port: number | null;
  username: string | null;
  database_name: string | null;
  has_password: boolean;
  uses_raw_url: boolean;
  masked_url: string | null;
  is_active: boolean;
  last_status: DatasourceLastStatus | null;
  last_error: string | null;
  last_tested_at: IsoDateTime | null;
  created_at: IsoDateTime | null;
  updated_at: IsoDateTime | null;
}

/** Runtime view of the currently active source (`active_status`). */
export interface DatasourceActiveStatus {
  configured: boolean;
  available: boolean;
  dialect: string;
  error: string | null;
  active_id: number | null;
  active_name: string | null;
}

export interface DatasourcesResponse {
  items: DatasourcePublic[];
  active_status: DatasourceActiveStatus;
}

export interface DatasourceTestRequest {
  datasource_id?: number | null;
  db_type?: string | null;
  host?: string | null;
  port?: number | null;
  username?: string | null;
  password?: string | null;
  database_name?: string | null;
  raw_url?: string | null;
}

/**
 * `POST /datasources/test` result. `ok=true` may still carry
 * `missing_tables` when the schema is incomplete; `tables` values are row
 * counts or `null` when the count query failed.
 */
export interface DatasourceTestResult {
  ok: boolean;
  dialect: string;
  server_version: string | null;
  duration_ms: number;
  tables: Record<string, number | null>;
  missing_tables: string[];
  schema_ready: boolean;
  message: string;
  error: string | null;
  datasource_id: number | null;
}

export interface DatasourceCreateRequest {
  name: string;
  db_type?: string;
  host?: string | null;
  port?: number;
  username?: string | null;
  password?: string | null;
  database_name?: string | null;
  raw_url?: string | null;
  activate?: boolean;
}

export interface DatasourceUpdateRequest {
  name?: string;
  db_type?: string;
  host?: string | null;
  port?: number;
  username?: string | null;
  password?: string | null;
  database_name?: string | null;
  raw_url?: string | null;
}

export interface DatasourceReloadResult {
  reloaded: boolean;
  configured: boolean;
  available: boolean;
  dialect: string;
  error: string | null;
  /** Derived tables cleared by the identity change, keyed by table name. */
  cleared: Record<string, number>;
}

export interface DatasourceMutationResponse {
  item: DatasourcePublic;
  active_status: DatasourceActiveStatus;
  reload: DatasourceReloadResult | null;
}

export interface DatasourceDeleteResponse {
  ok: boolean;
  active_status: DatasourceActiveStatus;
}

/** Aggregated result of the header “全部巡检” action. */
export interface InstanceCheckSummary {
  target_id: number;
  name: string;
  overall_status: InstanceStatus;
  http_status: number | null;
  response_ms: number | null;
  checked_at: IsoDateTime;
  error: string | null;
}

export interface CheckAllInstancesResult {
  checked: number;
  failed: number;
  /** Counts keyed by `healthy | warning | unhealthy | unreachable`. */
  by_status: Record<string, number>;
  /** Summary rows from `POST /instances/check-all` (no deep check payload). */
  summaries: InstanceCheckSummary[];
  /** Full health rows, only populated by the per-instance fallback path. */
  results: InstanceHealth[];
  errors: Array<{ target_id: number; message: string }>;
}
