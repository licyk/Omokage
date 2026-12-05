import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it } from 'vitest';
import type { Job } from '@/stores/jobs';
import { isNewer, shownState, useJobsStore } from '@/stores/jobs';

const job = (p: Partial<Job>): Job => ({
  id: 'j1', kind: 'inspect', model: 'wd-vit-v3', status: 'queued', waiting_for: null, priority: 0, error: null, resources: {}, created_at: '2026-12-03T00:00:00', started_at: null, finished_at: null, origin: null, step: null, total: null, ...p,
});

describe('jobs store event ordering', () => {
  beforeEach(() => setActivePinia(createPinia()));

  it('never goes back in a job life', () => {
    expect(isNewer(job({ status: 'running', step: 1 }), job({ status: 'queued' }))).toBe(false);
    expect(isNewer(job({ status: 'completed', finished_at: '2026-12-03T00:00:05' }), job({ status: 'running', step: 9 }))).toBe(false);
    expect(isNewer(job({ status: 'queued' }), job({ status: 'waiting' }))).toBe(true);
    expect(isNewer(job({ status: 'waiting' }), job({ status: 'queued' }))).toBe(true);
    // An event with an earlier step than the one held is stale; a new run (another total) starts over.
    expect(isNewer(job({ status: 'running', step: 3, total: 4 }), job({ status: 'running', step: 1, total: 4 }))).toBe(false);
    expect(isNewer(job({ status: 'running', step: 1, total: 4 }), job({ status: 'running', step: 1, total: 2 }))).toBe(true);
  });

  it('keeps the newest of an event racing a REST snapshot, and announces a finish once', () => {
    const store = useJobsStore();
    const finished: string[] = [];
    store.onFinished((j, origin) => finished.push(`${j.id}@${origin}`));
    expect(store.upsert(job({ status: 'queued' }), 'inspect')).toBe(true);
    expect(store.upsert(job({ status: 'running', step: 1 }))).toBe(true);
    // A REST list fetched before the job started arrives late.
    store.loadActive([job({ status: 'queued' })]);
    expect(store.byId.j1.status).toBe('running');
    expect(store.upsert(job({ status: 'completed', finished_at: '2026-12-03T00:00:05' }))).toBe(true);
    expect(store.upsert(job({ status: 'running', step: 9 }))).toBe(false);
    store.upsert(job({ status: 'completed', finished_at: '2026-12-03T00:00:05' }));
    expect(finished).toEqual(['j1@inspect']);
    expect(store.fromScreen('inspect').map((j) => j.id)).toEqual(['j1']);
    expect(store.active).toEqual([]);
    store.remove(['j1']);
    expect(store.all).toEqual([]);
  });

  it('trusts the run it watched over a listing that has not caught up', () => {
    // The reported case: `run.finished` arrived, the queue still calls the task queued.
    expect(shownState('completed', 'queued')).toBe('completed');
    expect(shownState('failed', 'running')).toBe('failed');
    // A run still going follows the queue, which knows when it was admitted.
    expect(shownState('queued', 'running')).toBe('running');
    // Nothing from one side is no reason to show nothing.
    expect(shownState('running', null)).toBe('running');
    expect(shownState(null, 'waiting')).toBe('waiting');
    expect(shownState(null, null)).toBe('queued');
  });
});
