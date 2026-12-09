/**
 * Typed client + TanStack Query hooks for the Extensible Multi-Service
 * Monitoring Hub (`/plugins`, `/services/*`).
 *
 * These types mirror the backend contract 1:1:
 * - `backend/app/api/routers/services.py`
 * - `backend/app/services/service_hub_service.py`
 * - `backend/app/plugins/base.py` (`PluginFieldSpec`, `PluginMetadata`, `ProbeResult`)
 */

import {
  useMutation,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { apiDelete, apiGet, apiPatch, apiPost, type OpsApiError } from './client';
import { useOpsQuery, type OpsQueryOptions } from './queries';

/** Structural subset of the design-system `BadgeTone` (keeps the API layer UI-free). */
export type ServiceStatusTone = 'ok' | 'warn' | 'danger' | 'muted';

/* ------------------------------------------------------------------ */
/* Plugin metadata                                                     */
/* ------------------------------------------------------------------ */

export type ServiceFieldType = 'text' | 'number' | 'password' | 'boolean' | 'select';

export type ServiceProbeStatus = 'healthy' | 'warning' | 'unhealthy' | 'unreachable';

export interface ServiceFieldOption {
  value: string;
  label: string;
}

/** Mirrors `app.plugins.base.PluginFieldSpec.to_dict()`. */
export interface ServicePluginFieldSpec {
  key: string;
  label: string;
  field_type: ServiceFieldType;
  /** Alias emitted by the backend for `field_type`. */
  type: ServiceFieldType;
  required: boolean;
  default: unknown;
  placeholder: string | null;
  options: ServiceFieldOption[];
  help_text: string | null;
}

/** Mirrors `app.plugins.base.PluginMetadata.to_dict()`. */
export interface ServicePluginMetadata {
  plugin_type: string;
  display_name: string;
  category: string;
  description: string;
  icon: string;
  capabilities: string[];
  config_schema: ServicePluginFieldSpec[];
}

/** `GET /plugins` returns both keys (`items` and the legacy `plugins` alias). */
export interface ServicePluginsResponse {
  items: ServicePluginMetadata[];
  plugins: ServicePluginMetadata[];
}

/* ------------------------------------------------------------------ */
/* Probe payloads                                                      */
/* ------------------------------------------------------------------ */

/** Mirrors `app.plugins.base.ProbeResult.to_dict()`. */
export interface ServiceProbe {
  status: ServiceProbeStatus;
  latency_ms: number | null;
  summary: string;
  metrics: Record<string, unknown>;
  details: Record<string, unknown>;
  error: string | null;
}

/**
 * `_probe_fields()` flattens the probe onto the response root next to `probe`.
 * Every mutating endpoint and `/services/test` carries these fields.
 */
export interface ServiceProbeFields {
  status: ServiceProbeStatus;
  latency_ms: number | null;
  summary: string;
  metrics: Record<string, unknown>;
  details: Record<string, unknown>;
  error: string | null;
}

/* ------------------------------------------------------------------ */
/* Service registry                                                    */
/* ------------------------------------------------------------------ */

/** Mirrors `ServiceHubService._service_payload()`. */
export interface ServiceItem {
  id: number;
  name: string;
  plugin_type: string;
  plugin_display_name: string | null;
  category: string | null;
  icon: string | null;
  capabilities: string[];
  description: string;
  group_name: string;
  /** Plugin-normalized config with password fields replaced by `***`. */
  config: Record<string, unknown>;
  enabled: boolean;
  poll_interval_s: number;
  last_status: ServiceProbeStatus | null;
  /** Alias emitted by the backend for `last_status`. */
  status: ServiceProbeStatus | null;
  last_latency_ms: number | null;
  last_summary: string | null;
  last_metrics: Record<string, unknown>;
  /** Alias emitted by the backend for `last_metrics`. */
  metrics: Record<string, unknown>;
  last_error: string | null;
  last_probed_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  availability_pct: number | null;
  availability_window_hours: number;
  probe_count: number;
}

/** Mirrors `routers.services._service_summary()`. */
export interface ServicesSummary {
  total: number;
  enabled: number;
  healthy: number;
  warning: number;
  unhealthy: number;
  unreachable: number;
}

/** `GET /services`. */
export interface ServicesResponse {
  items: ServiceItem[];
  groups: string[];
  summary: ServicesSummary;
}

/* ------------------------------------------------------------------ */
/* Requests                                                            */
/* ------------------------------------------------------------------ */

export interface ServiceTestRequest {
  plugin_type: string;
  config: Record<string, unknown>;
}

export interface ServiceCreateRequest {
  name: string;
  plugin_type: string;
  config: Record<string, unknown>;
  description?: string;
  group_name?: string;
  enabled?: boolean;
  poll_interval_s?: number;
}

export interface ServiceUpdateRequest {
  name?: string;
  plugin_type?: string;
  description?: string;
  group_name?: string;
  enabled?: boolean;
  poll_interval_s?: number;
  config?: Record<string, unknown>;
}

/* ------------------------------------------------------------------ */
/* Responses                                                           */
/* ------------------------------------------------------------------ */

/** `POST /services/test`. */
export interface ServiceTestResponse extends ServiceProbeFields {
  plugin_type: string;
  /** Plugin-normalized config with secrets masked. */
  config: Record<string, unknown>;
  probe: ServiceProbe;
}

/** `POST /services` and `PATCH /services/{id}`. */
export interface ServiceMutationResponse extends ServiceProbeFields {
  item: ServiceItem;
  probe: ServiceProbe;
}

/** `POST /services/{id}/probe`. */
export interface ServiceProbeResponse extends ServiceProbeFields {
  service_id: number;
  snapshot_id: number | null;
  item: ServiceItem;
  probe: ServiceProbe;
}

/** `POST /services/probe-all`. */
export interface ServiceProbeAllResponse {
  checked: number;
  by_status: Record<string, number>;
  errors: number;
  items: ServiceProbeResponse[];
  as_of: string;
}

/** One row of `GET /services/{id}/history`. Newest first in the payload. */
export interface ServiceHistorySnapshot {
  id: number | null;
  probed_at: string | null;
  status: ServiceProbeStatus | null;
  latency_ms: number | null;
  summary: string | null;
  metrics: Record<string, unknown>;
  error: string | null;
}

/** `GET /services/{id}/history`. */
export interface ServiceHistoryResponse {
  service_id: number;
  name: string;
  plugin_type: string;
  window_hours: number;
  since: string;
  /** Newest first. */
  items: ServiceHistorySnapshot[];
  /** Oldest → newest. */
  sparkline: Array<number | null>;
  /** Alias emitted by the backend for `sparkline`. */
  latency_sparkline: Array<number | null>;
  availability_pct: number | null;
  probe_count: number;
}

export interface ServiceDeleteResponse {
  ok: boolean;
}

/* ------------------------------------------------------------------ */
/* Query keys                                                          */
/* ------------------------------------------------------------------ */

export const serviceQueryKeys = {
  plugins: ['service-hub', 'plugins'] as const,
  list: ['service-hub', 'services'] as const,
  history: (serviceId: number, windowHours = 24) =>
    ['service-hub', 'history', serviceId, windowHours] as const,
};

/* ------------------------------------------------------------------ */
/* Queries                                                             */
/* ------------------------------------------------------------------ */

/** Registered monitoring plugins and their dynamic form schemas. */
export function useServicePlugins(options: OpsQueryOptions = {}) {
  return useOpsQuery<ServicePluginsResponse>(
    serviceQueryKeys.plugins,
    '/plugins',
    undefined,
    { tier: 'T3', staleTime: 10 * 60_000, ...options },
  );
}

/** Every monitored service with live status, metrics and 24 h availability. */
export function useServices(options: OpsQueryOptions = {}) {
  return useOpsQuery<ServicesResponse>(serviceQueryKeys.list, '/services', undefined, {
    tier: 'T1',
    ...options,
  });
}

/** Probe snapshots for one service over a rolling window (default 24 h). */
export function useServiceHistory(
  serviceId: number | null | undefined,
  windowHours = 24,
  options: OpsQueryOptions = {},
) {
  const id = typeof serviceId === 'number' ? serviceId : 0;
  return useOpsQuery<ServiceHistoryResponse>(
    serviceQueryKeys.history(id, windowHours),
    `/services/${id}/history`,
    { window_hours: windowHours },
    { tier: 'T1', enabled: Boolean(serviceId), ...options },
  );
}

/* ------------------------------------------------------------------ */
/* Cache helpers                                                       */
/* ------------------------------------------------------------------ */

function computeSummary(items: ServiceItem[]): ServicesSummary {
  const summary: ServicesSummary = {
    total: items.length,
    enabled: 0,
    healthy: 0,
    warning: 0,
    unhealthy: 0,
    unreachable: 0,
  };
  for (const item of items) {
    if (item.enabled) summary.enabled += 1;
    const status = item.last_status;
    if (status === 'healthy') summary.healthy += 1;
    else if (status === 'warning') summary.warning += 1;
    else if (status === 'unhealthy') summary.unhealthy += 1;
    else summary.unreachable += 1;
  }
  return summary;
}

function mergeServiceItems(previous: ServiceItem[], incoming: ServiceItem[]): ServiceItem[] {
  if (incoming.length === 0) return previous;
  const byId = new Map(incoming.map((item) => [item.id, item]));
  const existing = new Set(previous.map((item) => item.id));
  const merged = previous.map((item) => byId.get(item.id) ?? item);
  for (const item of incoming) {
    if (!existing.has(item.id)) merged.push(item);
  }
  return merged;
}

function seedServices(queryClient: QueryClient, incoming: ServiceItem[]): void {
  if (incoming.length === 0) return;
  queryClient.setQueryData<ServicesResponse>(serviceQueryKeys.list, (previous) => {
    if (!previous) return previous;
    const items = mergeServiceItems(previous.items, incoming);
    return {
      ...previous,
      items,
      groups: Array.from(new Set(items.map((item) => item.group_name || '默认分组'))).sort(),
      summary: computeSummary(items),
    };
  });
}

function dropService(queryClient: QueryClient, serviceId: number): void {
  queryClient.setQueryData<ServicesResponse>(serviceQueryKeys.list, (previous) => {
    if (!previous) return previous;
    const items = previous.items.filter((item) => item.id !== serviceId);
    return {
      ...previous,
      items,
      groups: Array.from(new Set(items.map((item) => item.group_name || '默认分组'))).sort(),
      summary: computeSummary(items),
    };
  });
  queryClient.removeQueries({ queryKey: ['service-hub', 'history', serviceId] });
}

function invalidateServices(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: ['service-hub'] });
}

function invalidateHistory(queryClient: QueryClient, serviceId: number): void {
  void queryClient.invalidateQueries({
    queryKey: ['service-hub', 'history', serviceId],
  });
}

/* ------------------------------------------------------------------ */
/* Mutations                                                           */
/* ------------------------------------------------------------------ */

/** Live connectivity check — never persists a service. */
export function useTestService() {
  return useMutation<ServiceTestResponse, OpsApiError, ServiceTestRequest>({
    mutationFn: (body) => apiPost<ServiceTestResponse>('/services/test', body),
  });
}

export function useCreateService() {
  const queryClient = useQueryClient();
  return useMutation<ServiceMutationResponse, OpsApiError, ServiceCreateRequest>({
    mutationFn: (body) => apiPost<ServiceMutationResponse>('/services', body),
    onSuccess: (response) => {
      seedServices(queryClient, [response.item]);
      invalidateServices(queryClient);
    },
  });
}

export interface UpdateServiceVariables {
  id: number;
  body: ServiceUpdateRequest;
}

export function useUpdateService() {
  const queryClient = useQueryClient();
  return useMutation<ServiceMutationResponse, OpsApiError, UpdateServiceVariables>({
    mutationFn: ({ id, body }) =>
      apiPatch<ServiceMutationResponse>(`/services/${id}`, body),
    onSuccess: (response) => {
      seedServices(queryClient, [response.item]);
      invalidateHistory(queryClient, response.item.id);
      invalidateServices(queryClient);
    },
  });
}

export function useDeleteService() {
  const queryClient = useQueryClient();
  return useMutation<ServiceDeleteResponse, OpsApiError, number>({
    mutationFn: (id) => apiDelete<ServiceDeleteResponse>(`/services/${id}`),
    onSuccess: (response, id) => {
      if (response.ok) dropService(queryClient, id);
      invalidateServices(queryClient);
    },
  });
}

/** Probe one service immediately and persist a snapshot. */
export function useProbeService() {
  const queryClient = useQueryClient();
  return useMutation<ServiceProbeResponse, OpsApiError, number>({
    mutationFn: (id) => apiPost<ServiceProbeResponse>(`/services/${id}/probe`),
    onSuccess: (response) => {
      seedServices(queryClient, [response.item]);
      invalidateHistory(queryClient, response.service_id);
      invalidateServices(queryClient);
    },
  });
}

/** Probe every enabled service in parallel (backend concurrency 4). */
export function useProbeAllServices() {
  const queryClient = useQueryClient();
  return useMutation<ServiceProbeAllResponse, OpsApiError, void>({
    mutationFn: () => apiPost<ServiceProbeAllResponse>('/services/probe-all'),
    onSuccess: (response) => {
      seedServices(
        queryClient,
        response.items.map((item) => item.item),
      );
      invalidateServices(queryClient);
    },
  });
}

/* ------------------------------------------------------------------ */
/* Presentation helpers shared by the hub page                         */
/* ------------------------------------------------------------------ */

export const SERVICE_STATUS_LABELS: Record<ServiceProbeStatus, string> = {
  healthy: '正常',
  warning: '告警',
  unhealthy: '异常',
  unreachable: '不可达',
};

export const SERVICE_STATUS_TONES: Record<ServiceProbeStatus, ServiceStatusTone> = {
  healthy: 'ok',
  warning: 'warn',
  unhealthy: 'danger',
  unreachable: 'danger',
};

export const SERVICE_STATUS_COLORS: Record<ServiceProbeStatus, string> = {
  healthy: 'var(--ok)',
  warning: 'var(--warn)',
  unhealthy: 'var(--danger)',
  unreachable: 'var(--danger)',
};

export function isServiceProbeStatus(value: unknown): value is ServiceProbeStatus {
  return (
    value === 'healthy' ||
    value === 'warning' ||
    value === 'unhealthy' ||
    value === 'unreachable'
  );
}

export function serviceStatusLabel(status: string | null | undefined): string {
  return isServiceProbeStatus(status) ? SERVICE_STATUS_LABELS[status] : '未知';
}

export function serviceStatusTone(status: string | null | undefined): ServiceStatusTone {
  return isServiceProbeStatus(status) ? SERVICE_STATUS_TONES[status] : 'muted';
}

export function serviceStatusColor(status: string | null | undefined): string {
  return isServiceProbeStatus(status) ? SERVICE_STATUS_COLORS[status] : 'var(--text-faint)';
}

export function pluginMetadataOf(
  plugins: ServicePluginMetadata[] | undefined,
  pluginType: string | null | undefined,
): ServicePluginMetadata | null {
  if (!pluginType) return null;
  return plugins?.find((plugin) => plugin.plugin_type === pluginType) ?? null;
}

/** Fresh fetch helpers, useful for imperative lookups outside hooks. */
export function fetchPlugins(): Promise<ServicePluginsResponse> {
  return apiGet<ServicePluginsResponse>('/plugins');
}

export function fetchServices(): Promise<ServicesResponse> {
  return apiGet<ServicesResponse>('/services');
}
