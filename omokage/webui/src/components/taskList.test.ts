import { describe, expect, it } from 'vitest';
import type { Job } from '@/api/types';
import { mergeTasks } from '@/components/taskList';
import type { Job as StoredJob } from '@/stores/jobs';

const listed = (p: Partial<Job>): Job => ({
  id: 'j1',
  kind: 'inspect',
  title: 'WD ViT v3',
  state: 'completed',
  waiting_for: null,
  progress: 1,
  step: '1/1',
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

const live = (p: Partial<StoredJob>): StoredJob => ({
  id: 'j1',
  kind: 'inspect',
  model: 'wd-vit-v3',
  status: 'running',
  waiting_for: null,
  priority: 0,
  error: null,
  resources: {},
  created_at: null,
  started_at: null,
  finished_at: null,
  origin: 'inspect',
  step: null,
  total: null,
  ...p,
});

describe('one list of tasks', () => {
  it('does not take a finished task back to running when the socket is behind', () => {
    // The reported case: the run ended (the log says `run.finished · completed`), while the store's
    // last word was still `running` — its end event never reached this page.
    const [task] = mergeTasks([listed({ state: 'completed', progress: 1 })], [live({ status: 'running' })]);
    expect(task.state).toBe('completed');
    expect(task.progress).toBe(1);
  });

  it('takes a run that finished first-hand as finished, whatever the listing says', () => {
    const [task] = mergeTasks([listed({ state: 'queued', progress: null })], [live({ status: 'completed', step: 1, total: 1 })]);
    expect(task.state).toBe('completed');
    expect(task.progress).toBe(1);
  });

  it('follows a running task and keeps its fraction with it', () => {
    const [task] = mergeTasks([listed({ state: 'queued', progress: null, step: null })], [live({ status: 'running', step: 1, total: 2 })]);
    expect(task.state).toBe('running');
    expect(task.step).toBe('1/2');
    expect(task.progress).toBe(0.5);
  });

  it('lists what is still running before what ended', () => {
    const tasks = mergeTasks([listed({ id: 'a', state: 'completed' })], [live({ id: 'b', status: 'running' })]);
    expect(tasks.map((t) => t.id)).toEqual(['b', 'a']);
  });

  it('leaves the listing untouched', () => {
    const listing = [listed({ state: 'queued', progress: null })];
    mergeTasks(listing, [live({ status: 'completed' })]);
    expect(listing[0].state).toBe('queued');
  });
});
