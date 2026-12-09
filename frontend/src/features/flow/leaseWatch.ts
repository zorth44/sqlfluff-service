/**
 * Lease-watch derivation for the Queue page.
 *
 * A task may only appear in the countdown list while it is genuinely
 * `IN_PROGRESS`. Lane samples and worker task refs are server snapshots, but a
 * stale read-model row or a mismatched clock must never turn a finished task
 * into a multi-hour countdown, so both sources are defensively filtered by
 * status and de-duplicated by `task_id`.
 */

import type { QueueLane, TaskRef, WorkerInfo } from '@/api/types';

export interface LeaseWatchItem {
  task_id: string;
  job_id: string;
  worker_id: string | null;
  lease_remaining_s: number | null | undefined;
}

const LEASE_LANES = new Set(['running', 'expired_lease']);

function isRunning(status: TaskRef['status'] | string | null | undefined): boolean {
  return status === 'IN_PROGRESS';
}

export function deriveLeaseWatch(
  lanes: readonly QueueLane[] | null | undefined,
  workers: readonly WorkerInfo[] | null | undefined,
  limit = 10,
): LeaseWatchItem[] {
  const map = new Map<string, LeaseWatchItem>();

  for (const lane of lanes ?? []) {
    if (!LEASE_LANES.has(lane.id)) continue;
    for (const sample of lane.samples ?? []) {
      if (!isRunning(sample.status)) continue;
      map.set(sample.task_id, {
        task_id: sample.task_id,
        job_id: sample.job_id,
        worker_id: sample.worker_id ?? null,
        lease_remaining_s: sample.lease_remaining_s,
      });
    }
  }

  for (const worker of workers ?? []) {
    for (const task of worker.tasks ?? []) {
      if (!isRunning(task.status)) continue;
      if (map.has(task.task_id)) continue;
      map.set(task.task_id, {
        task_id: task.task_id,
        job_id: task.job_id,
        worker_id: task.worker_id ?? worker.worker_id,
        lease_remaining_s: task.lease_remaining_s,
      });
    }
  }

  return [...map.values()]
    .sort(
      (a, b) =>
        (a.lease_remaining_s ?? Number.POSITIVE_INFINITY) -
        (b.lease_remaining_s ?? Number.POSITIVE_INFINITY),
    )
    .slice(0, Math.max(0, limit));
}
