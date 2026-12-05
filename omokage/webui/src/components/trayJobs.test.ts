import { describe, expect, it } from 'vitest';
import type { Job } from '@/api/types';
import { trayCounts, trayJobs } from '@/components/trayJobs';

const task = (p: Partial<Job>): Job => ({
  id: 'j1',
  kind: 'inspect',
  title: 'WD ViT v3',
  state: 'running',
  waiting_for: null,
  progress: 0.5,
  step: '1/2',
  message: null,
  error: null,
  request: {},
  result: null,
  origin: 'inspect',
  created_at: null,
  started_at: null,
  finished_at: null,
  can_retry: false,
  can_run_anyway: false,
  transfer: null,
  ...p,
});

describe("the footer's tasks", () => {
  it('keeps only what is still going, so an ended task leaves the tray', () => {
    // The reported case: two runs finished, and the footer still said "2 jobs · 0 running · 2 waiting".
    const jobs = [task({ id: 'a', state: 'completed' }), task({ id: 'b', state: 'completed' })];
    expect(trayJobs(jobs)).toEqual([]);
  });

  it('keeps a task that runs or waits, whatever it ended with', () => {
    const jobs = [task({ id: 'a', state: 'running' }), task({ id: 'b', state: 'queued' }), task({ id: 'c', state: 'waiting' })];
    expect(trayJobs(jobs).map((j) => j.id)).toEqual(['a', 'b', 'c']);
  });

  it('drops every ended state, not only a completed one', () => {
    const jobs = ['failed', 'cancelled', 'partial', 'interrupted'].map((state, i) => task({ id: `j${i}`, state: state as Job['state'] }));
    expect(trayJobs(jobs)).toEqual([]);
  });

  it('counts what is left as running and waiting, never an ended task as waiting', () => {
    expect(trayCounts([task({ id: 'a', state: 'running' }), task({ id: 'b', state: 'queued' })])).toEqual({ running: 1, waiting: 1 });
    expect(trayCounts([task({ id: 'a', state: 'completed' }), task({ id: 'b', state: 'completed' })])).toEqual({ running: 0, waiting: 0 });
  });
});
