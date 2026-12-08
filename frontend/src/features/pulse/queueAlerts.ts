/**
 * Queue alert derivation shared by the Overview and Wall pages.
 *
 * These mirror the contract thresholds exactly, so the console can explain why
 * an alert exists even when `/pulse/overview.alerts` is empty or degraded:
 *   pending_total > 500 · oldest_pending_age_s > 300 · active workers = 0 ·
 *   expired_lease > 0 · null_lease > 0
 */

import type { AlertItem, AlertSeverity, QueueSummary, WorkerPulse } from '@/api/types';
import { formatDurationSec, formatInteger } from '@/lib/format';
import { severityCss } from '@/lib/severity';

export const QUEUE_THRESHOLDS = {
  pendingTotal: 500,
  oldestPendingSeconds: 300,
} as const;

export interface QueueAlert extends AlertItem {
  /** The threshold expression that produced this alert, rendered in mono. */
  rule: string;
}

const ALERT_WEIGHT: Record<string, number> = {
  BLOCKER: 0,
  critical: 0,
  CRITICAL: 1,
  danger: 1,
  warn: 2,
  MAJOR: 3,
  MINOR: 4,
  INFO: 5,
  info: 5,
  ok: 6,
  UNKNOWN: 7,
};

export function alertWeight(severity: AlertSeverity): number {
  const key = String(severity).toUpperCase();
  return ALERT_WEIGHT[key] ?? ALERT_WEIGHT[String(severity)] ?? 9;
}

const SPECIAL_ALERT_COLOR: Record<string, string> = {
  ok: 'var(--ok)',
  warn: 'var(--warn)',
  info: 'var(--sev-info)',
};

export function alertColor(severity: AlertSeverity): string {
  return SPECIAL_ALERT_COLOR[severity] ?? severityCss(severity);
}

export function deriveQueueAlerts(
  queue: QueueSummary | null | undefined,
  workers: WorkerPulse | null | undefined,
): QueueAlert[] {
  if (!queue) return [];

  const alerts: QueueAlert[] = [];

  if (queue.pending_total > QUEUE_THRESHOLDS.pendingTotal) {
    alerts.push({
      id: 'pending-total',
      severity: queue.pending_total > QUEUE_THRESHOLDS.pendingTotal * 4 ? 'CRITICAL' : 'warn',
      title: `待处理任务积压 ${formatInteger(queue.pending_total)}`,
      detail: `pending_total 超过阈值 ${QUEUE_THRESHOLDS.pendingTotal}`,
      rule: `pending_total > ${QUEUE_THRESHOLDS.pendingTotal}`,
      href: '/queue',
    });
  }

  if (
    queue.oldest_pending_age_s !== null &&
    queue.oldest_pending_age_s > QUEUE_THRESHOLDS.oldestPendingSeconds
  ) {
    alerts.push({
      id: 'oldest-pending',
      severity: queue.oldest_pending_age_s > QUEUE_THRESHOLDS.oldestPendingSeconds * 3 ? 'CRITICAL' : 'warn',
      title: `最老待处理等待 ${formatDurationSec(queue.oldest_pending_age_s)}`,
      detail: `oldest_pending_age_s 超过阈值 ${QUEUE_THRESHOLDS.oldestPendingSeconds}s`,
      rule: `oldest_pending_age_s > ${QUEUE_THRESHOLDS.oldestPendingSeconds}`,
      href: '/queue',
    });
  }

  if ((workers?.active ?? 0) === 0) {
    alerts.push({
      id: 'zero-active-workers',
      severity: 'CRITICAL',
      title: '无活跃 Worker',
      detail: `活跃 0 · 静默 ${formatInteger(workers?.silent ?? 0)} · 失联 ${formatInteger(workers?.dead ?? 0)}`,
      rule: 'active_workers = 0',
      href: '/queue',
    });
  }

  if (queue.expired_lease > 0) {
    alerts.push({
      id: 'expired-lease',
      severity: 'warn',
      title: `租约过期 ${formatInteger(queue.expired_lease)} 项待回收`,
      detail: '租约过期任务可被 Worker 重新领取',
      rule: 'expired_lease > 0',
      href: '/queue',
    });
  }

  if (queue.null_lease > 0) {
    alerts.push({
      id: 'null-lease',
      severity: 'BLOCKER',
      title: `不可回收任务 ${formatInteger(queue.null_lease)} 项`,
      detail: 'status=IN_PROGRESS 且 lease_expires_at IS NULL，需要人工介入',
      rule: 'null_lease > 0',
      href: '/trust/integrity',
    });
  }

  return alerts.sort((a, b) => alertWeight(a.severity) - alertWeight(b.severity));
}

/** Server alerts minus any title already derived client-side. */
export function mergeAlerts(derived: QueueAlert[], server: AlertItem[]): AlertItem[] {
  const titles = new Set(derived.map((alert) => alert.title));
  return [...derived, ...server.filter((alert) => !titles.has(alert.title))];
}
