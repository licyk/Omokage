import type { Job, JobState } from '@/api/types';
import type { Job as StoredJob } from '@/stores/jobs';
import { isFinished, shownState } from '@/stores/jobs';

/**
 * One list of tasks from the two sources that know them: the listing that was read, and what the
 * socket has seen since. The listing is left as it is — it belongs to the query cache — and neither
 * source may drag a task back: a finished one stays finished, and its last fraction with it.
 */
export function mergeTasks(listing: Job[], live: StoredJob[]): Job[] {
  const byId = new Map<string, Job>(listing.map((job) => [job.id, job]));
  for (const job of live) {
    const prev = byId.get(job.id);
    const state = shownState(prev?.state as JobState | undefined, job.status);
    const settled = isFinished(state);
    // A finished task keeps the progress it ended with: what it reached, not where it stopped being counted.
    const fraction = job.step != null && job.total != null ? job.step / job.total : null;
    const progress = settled ? (prev?.progress ?? fraction) : (fraction ?? prev?.progress ?? null);
    const step = settled ? (prev?.step ?? null) : job.step != null && job.total != null ? `${job.step}/${job.total}` : (prev?.step ?? null);
    byId.set(
      job.id,
      prev
        ? { ...prev, state, step, progress }
        : {
            id: job.id,
            kind: job.kind as Job['kind'],
            title: job.model || job.id,
            state,
            waiting_for: job.waiting_for,
            progress,
            step,
            message: null,
            error: job.error ? { code: 'failed', message: job.error, detail: {} } : null,
            request: {},
            result: null,
            origin: job.origin,
            created_at: null,
            started_at: null,
            finished_at: null,
            can_retry: false,
            can_run_anyway: false,
            transfer: null,
          },
    );
  }
  // The ones still running come first: they are what the panel is opened for.
  return [...byId.values()].sort((a, b) => Number(isFinished(a.state as JobState)) - Number(isFinished(b.state as JobState)));
}
