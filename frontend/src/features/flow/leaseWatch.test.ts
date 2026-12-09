import { describe, expect, it } from 'vitest';
import type { QueueLane, QueueLaneSample, TaskRef, WorkerInfo } from '@/api/types';
import { deriveLeaseWatch } from './leaseWatch';

function sample(overrides: Partial<QueueLaneSample> = {}): QueueLaneSample {
  return {
    task_id: 'task-1',
    job_id: 'job-1',
    file_name: 'query.sql',
    status: 'IN_PROGRESS',
    lease_remaining_s: 120,
    worker_id: 'worker-1',
    ...overrides,
  };
}

function lane(id: QueueLane['id'], samples: QueueLaneSample[]): QueueLane {
  return { id, count: samples.length, p50_age_s: null, p95_age_s: null, samples };
}

function task(overrides: Partial<TaskRef> = {}): TaskRef {
  return {
    task_id: 'task-1',
    job_id: 'job-1',
    status: 'IN_PROGRESS',
    worker_id: 'worker-1',
    lease_remaining_s: 120,
    ...overrides,
  };
}

function worker(id: string, tasks: TaskRef[]): WorkerInfo {
  return {
    worker_id: id,
    hostname: id,
    pid: 1,
    status: 'RUNNING',
    state: 'active',
    heartbeat_age_s: 3,
    current_task_count: tasks.length,
    tasks,
    version: null,
  };
}

describe('deriveLeaseWatch', () => {
  it('returns nothing when the live lanes and workers report no running tasks', () => {
    expect(deriveLeaseWatch([], [])).toEqual([]);
    expect(deriveLeaseWatch([lane('running', [])], [worker('w1', [])])).toEqual([]);
  });

  it('only watches IN_PROGRESS tasks', () => {
    const lanes = [
      lane('running', [
        sample({ task_id: 'running', status: 'IN_PROGRESS' }),
        sample({ task_id: 'ghost-success', status: 'SUCCESS' }),
        sample({ task_id: 'ghost-failure', status: 'FAILURE' }),
      ]),
    ];
    const workers = [
      worker('w1', [
        task({ task_id: 'running' }),
        task({ task_id: 'stale-pending', status: 'PENDING' }),
      ]),
    ];

    expect(deriveLeaseWatch(lanes, workers).map((item) => item.task_id)).toEqual([
      'running',
    ]);
  });

  it('includes expired leases and dedupes lane/worker snapshots by task id', () => {
    const lanes = [
      lane('running', [sample({ task_id: 'live', lease_remaining_s: 30 })]),
      lane('expired_lease', [
        sample({ task_id: 'expired', lease_remaining_s: -5 }),
      ]),
      lane('claimable', [sample({ task_id: 'claimable', status: 'PENDING' })]),
    ];
    const workers = [
      worker('w1', [
        task({ task_id: 'live', lease_remaining_s: 30, worker_id: null }),
        task({ task_id: 'expired', lease_remaining_s: -5 }),
        task({ task_id: 'worker-only', lease_remaining_s: 20, worker_id: null }),
        task({ task_id: 'ghost', status: 'SUCCESS', lease_remaining_s: 28_800 }),
      ]),
    ];

    const items = deriveLeaseWatch(lanes, workers, 10);
    expect(items.map((item) => item.task_id)).toEqual([
      'expired',
      'worker-only',
      'live',
    ]);
    expect(items[0].lease_remaining_s).toBe(-5);
    // The lane snapshot keeps its own worker attribution...
    expect(items[2].worker_id).toBe('worker-1');
    // ...and a worker-only task falls back to the owning worker card.
    expect(items[1].worker_id).toBe('w1');
  });

  it('sorts by remaining seconds and respects the limit', () => {
    const lanes = [
      lane('running', [
        sample({ task_id: 'c', lease_remaining_s: 300 }),
        sample({ task_id: 'a', lease_remaining_s: 10 }),
        sample({ task_id: 'b', lease_remaining_s: 60 }),
      ]),
    ];
    expect(deriveLeaseWatch(lanes, [], 2).map((item) => item.task_id)).toEqual([
      'a',
      'b',
    ]);
  });
});
