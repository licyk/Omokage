import type { Job, JobState } from '@/api/types';
import { isFinished } from '@/stores/jobs';

/**
 * The tasks a page's footer shows: the ones still going. A task that has ended leaves the tray at
 * once — the tray is where progress is watched, and the result has its own place on the page.
 */
export function trayJobs(jobs: Job[]): Job[] {
  return jobs.filter((job) => !isFinished(job.state as JobState));
}

/** How many of the tray's tasks run and how many wait, for the folded line. */
export function trayCounts(jobs: Job[]): { running: number; waiting: number } {
  // Counted from what the tray holds: an ended task is neither running nor waiting.
  const active = trayJobs(jobs);
  const running = active.filter((job) => job.state === 'running').length;
  return { running, waiting: active.length - running };
}
