import { defineStore } from 'pinia';
import { computed, reactive } from 'vue';
import type { Transfer } from '@/api/types';

/** A scheduled task's state as the queue and the event stream report it. */
export type JobState = 'queued' | 'waiting' | 'running' | 'completed' | 'failed' | 'cancelled' | 'partial' | 'interrupted';
/** A task as ``GET /api/v1/queue`` lists it (the columns of the ``scheduled`` table). */
export interface Job {
  id: string;
  kind: string;
  model: string;
  status: JobState;
  waiting_for: string | null;
  priority: number;
  error: string | null;
  resources: Record<string, number>;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  origin: string | null;
  /** ``current_stage`` of the queue listing: how far a run or a training job is, when active. */
  step: number | null;
  /** The run's item count, or a training job's steps. */
  total: number | null;
  /** How far it is, 0..1, as the running work reported it. */
  progress?: number | null;
  /** What it is on now: the file a download is fetching, the item a run is doing. */
  label?: string | null;
  /** A download's bytes, speed and time left, while it runs. */
  transfer?: Transfer | null;
}

const FINISHED: ReadonlySet<JobState> = new Set(['completed', 'failed', 'cancelled', 'partial', 'interrupted']);
export const isFinished = (state: JobState) => FINISHED.has(state);
export const isActive = (state: JobState) => !isFinished(state);

/**
 * How far along a job's life a state is. Events and REST snapshots can arrive out of order (an
 * event racing a fetch); a snapshot whose state is earlier than the one held is stale.
 * Queued and waiting share a rank: a job may move between them.
 */
export function stateRank(state: JobState): number {
  if (state === 'queued' || state === 'waiting') return 0;
  if (state === 'running') return 1;
  return 3;
}

/** Whether ``next`` should replace ``prev``: never go back in a job's life, never lose a finished result. */
export function isNewer(prev: Job | undefined, next: Job): boolean {
  if (!prev) return true;
  const a = stateRank(prev.status);
  const b = stateRank(next.status);
  if (b !== a) return b > a;
  if (a === 3) return (next.finished_at ?? '') >= (prev.finished_at ?? '');
  if (a === 1 && prev.step != null && next.step != null && prev.total === next.total) return next.step >= prev.step;
  return true;
}

/**
 * What to show for a task two sources know about: the page's own run events, and the queue's listing
 * of the same task. An end seen first-hand settles it — the run's `run.finished` is not a guess — and
 * otherwise the queue is the newer word.
 */
export function shownState(firstHand: JobState | null | undefined, queued: JobState | null | undefined): JobState {
  if (firstHand && isFinished(firstHand)) return firstHand;
  return queued ?? firstHand ?? 'queued';
}

type FinishedListener = (job: Job, origin: string | null) => void;

/**
 * Jobs this session knows about: every active job, and finished ones that were active while the page
 * was open, so a job card stays where it was started. Progress updates arrive here, not in the
 * query cache: they are frequent.
 */
export const useJobsStore = defineStore('jobs', () => {
  const byId = reactive<Record<string, Job>>({});
  /** The screen each job was started from, for "a job started on another screen finished" notices. */
  const origin = reactive<Record<string, string>>({});
  const listeners = new Set<FinishedListener>();

  function upsert(job: Job, from?: string): boolean {
    if (from && !origin[job.id]) origin[job.id] = from;
    const prev = byId[job.id];
    if (!isNewer(prev, job)) return false;
    byId[job.id] = job;
    if (prev && !isFinished(prev.status) && isFinished(job.status)) for (const l of listeners) l(job, origin[job.id] ?? null);
    return true;
  }

  /** Merge a REST snapshot of the active jobs. Jobs no longer active keep their last known state. */
  function loadActive(jobs: Job[]) {
    for (const j of jobs) upsert(j);
  }

  function remove(ids: string[]) {
    for (const id of ids) {
      delete byId[id];
      delete origin[id];
    }
  }

  const all = computed(() => Object.values(byId).sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || (a.id < b.id ? 1 : -1)));
  const active = computed(() => all.value.filter((j) => !isFinished(j.status)));
  const fromScreen = (screen: string) => all.value.filter((j) => origin[j.id] === screen);
  const onFinished = (listener: FinishedListener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };

  return { byId, origin, all, active, upsert, loadActive, remove, fromScreen, onFinished };
});
