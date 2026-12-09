import { stableParamsKey } from '@/lib/urlState';

/** Query-key factory. Keys are `[resource, params]` with stable serialization. */
export const queryKeys = {
  meta: ['meta'] as const,

  auth: {
    session: ['auth', 'session'] as const,
    activity: (params: object = {}) => ['auth', 'activity', stableParamsKey(params)] as const,
  },

  pulse: {
    overview: ['pulse', 'overview'] as const,
  },

  queue: {
    summary: ['queue', 'summary'] as const,
    lanes: ['queue', 'lanes'] as const,
    throughput: (window = '60m') => ['queue', 'throughput', window] as const,
  },

  workers: {
    list: ['workers'] as const,
    detail: (workerId: string) => ['worker', workerId] as const,
  },

  instances: {
    list: ['instances'] as const,
    detail: (targetId: number | string) => ['instance', String(targetId)] as const,
    history: (targetId: number | string, window = '24h') =>
      ['instance', String(targetId), 'history', window] as const,
  },

  datasources: {
    list: ['datasources'] as const,
  },

  jobs: {
    list: (params: object) => ['jobs', stableParamsKey(params)] as const,
    detail: (jobId: string) => ['job', jobId] as const,
    tasks: (jobId: string, params: object) =>
      ['job', jobId, 'tasks', stableParamsKey(params)] as const,
    timeline: (jobId: string) => ['job', jobId, 'timeline'] as const,
    statistics: (jobId: string) => ['job', jobId, 'statistics'] as const,
    violations: (jobId: string, params: object) =>
      ['job', jobId, 'violations', stableParamsKey(params)] as const,
    diff: (jobId: string, against: string) => ['job', jobId, 'diff', against] as const,
  },

  tasks: {
    detail: (taskId: string) => ['task', taskId] as const,
    violations: (taskId: string, params: object) =>
      ['task', taskId, 'violations', stableParamsKey(params)] as const,
    lintResult: (taskId: string) => ['task', taskId, 'lint'] as const,
  },

  failures: {
    list: (params: object) => ['failures', stableParamsKey(params)] as const,
    summary: (window: string) => ['failures', 'summary', window] as const,
    preflight: ['failures', 'preflight'] as const,
  },

  analytics: {
    trends: (params: object) => ['analytics', 'trends', stableParamsKey(params)] as const,
    scorecards: (params: object) => ['analytics', 'scorecards', stableParamsKey(params)] as const,
    sla: (params: object) => ['analytics', 'sla', stableParamsKey(params)] as const,
    rules: (params: object) => ['analytics', 'rules', stableParamsKey(params)] as const,
  },

  rules: {
    list: ['rules', 'catalog'] as const,
    gaps: (window: string) => ['rules', 'gaps', window] as const,
    detail: (ruleCode: string) => ['rule', ruleCode] as const,
  },

  integrity: {
    latest: ['integrity'] as const,
    clock: ['integrity', 'clock'] as const,
  },

  audit: {
    list: (params: object) => ['audit', stableParamsKey(params)] as const,
    detail: (id: number) => ['audit', String(id)] as const,
    verify: ['audit', 'verify'] as const,
  },

  search: (q: string) => ['search', q] as const,

  views: {
    list: (module: string) => ['views', module] as const,
  },

  settings: {
    thresholds: ['settings', 'thresholds'] as const,
  },

  users: {
    list: (params: object) => ['users', stableParamsKey(params)] as const,
  },

  diagnostics: {
    slowQueries: (params: object) => ['diagnostics', 'slow-queries', stableParamsKey(params)] as const,
    upstreamCalls: (params: object) =>
      ['diagnostics', 'upstream-calls', stableParamsKey(params)] as const,
  },
} as const;

export const qk = queryKeys;
