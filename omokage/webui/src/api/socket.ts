import type { QueryClient, QueryKey } from '@tanstack/vue-query';
import { io, type Socket } from 'socket.io-client';
import { BASE_PATH, BASE_URL } from '@/api/baseUrl';
import { keys } from '@/api/queries/keys';
import type { ComputeUsage, Job, RunEvent, ServerEvents, TrainingJob, Transfer } from '@/api/types';
import { useAuthStore } from '@/stores/auth';
import { isFinished, useJobsStore, type Job as StoredJob } from '@/stores/jobs';

type Listeners = { [K in keyof ServerEvents]: (payload: ServerEvents[K]) => void };

let socket: Socket<Listeners> | null = null;

/** Invalidate a query key at most once per interval, so bursts of events cause one refetch. */
export function createInvalidator(qc: QueryClient, delay = 300) {
  const pending = new Map<string, QueryKey>();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const flush = () => {
    timer = undefined;
    for (const key of pending.values()) qc.invalidateQueries({ queryKey: key });
    pending.clear();
  };
  return (key: QueryKey) => {
    pending.set(JSON.stringify(key), key);
    if (!timer) timer = setTimeout(flush, delay);
  };
}

/** A task as the store keeps it, from a ``job_updated`` event (which carries only what changed). */
export function patchJob(prev: StoredJob | undefined, event: ServerEvents['job_updated']): StoredJob {
  const done = typeof event.step === 'number' ? event.step : null;
  const total = event.total ?? prev?.total ?? null;
  return {
    id: event.job,
    kind: event.kind || prev?.kind || '',
    model: event.model || prev?.model || '',
    status: (event.status || prev?.status || 'queued') as StoredJob['status'],
    waiting_for: event.waiting_for ?? prev?.waiting_for ?? null,
    priority: prev?.priority ?? 0,
    error: event.error ?? prev?.error ?? null,
    resources: prev?.resources ?? {},
    created_at: prev?.created_at ?? null,
    started_at: prev?.started_at ?? null,
    finished_at: event.status && isFinished(event.status as StoredJob['status']) ? (prev?.finished_at ?? new Date().toISOString()) : (prev?.finished_at ?? null),
    origin: prev?.origin ?? null,
    step: done,
    total,
    progress: typeof event.progress === 'number' ? event.progress : (prev?.progress ?? null),
    label: event.label ?? prev?.label ?? null,
    transfer: (event.transfer as Transfer | null | undefined) ?? prev?.transfer ?? null,
  };
}

/** Listeners for an open run's events (the Inspect page while it streams by socket, a job's log). */
const runListeners = new Map<string, Set<(event: RunEvent) => void>>();
export function onRunEvents(runId: string, listener: (event: RunEvent) => void): () => void {
  const set = runListeners.get(runId) ?? new Set();
  set.add(listener);
  runListeners.set(runId, set);
  return () => set.delete(listener);
}

/** Listeners for a task's log lines (the open log viewers). */
const logListeners = new Map<string, Set<(lines: string[]) => void>>();
export function onTaskLog(jobId: string, listener: (lines: string[]) => void): () => void {
  const set = logListeners.get(jobId) ?? new Set();
  set.add(listener);
  logListeners.set(jobId, set);
  return () => set.delete(listener);
}

/** The queries a finished task of each kind changes. */
const AFFECTS: Record<string, QueryKey[]> = {
  inspect: [keys.outputs, keys.runHistory({})],
  train: [keys.experiments, keys.models, keys.outputs],
  download: [keys.models, keys.runtime],
  asset_download: [keys.assets, keys.models],
  model_import: [keys.models],
  engine_op: [keys.models],
  download_batch: [keys.models, keys.assets],
  dataset_prepare: [keys.experiments],
};

/**
 * Connect once. REST stays the source of truth: events patch or invalidate the queries they affect,
 * and a reconnect refetches what is on screen.
 */
export function connectSocket(qc: QueryClient): Socket<Listeners> {
  if (socket) return socket;
  const jobs = useJobsStore();
  const invalidate = createInvalidator(qc);
  // A download's bytes move several times a second; its model row needs one refresh, not one per chunk.
  const invalidateSlowly = createInvalidator(qc, 1000);
  // socket.io's own path, below where the page is served: the server answers the realm it was
  // mounted at, whether that is a host's mount or the server's own root.
  socket = io(new URL(BASE_URL).origin, {
    path: `${BASE_PATH}/socket.io`,
    auth: (cb) => cb({ token: useAuthStore().token }),
    transports: ['websocket', 'polling'],
    reconnectionDelay: 1000,
    reconnectionDelayMax: 10_000,
  });

  socket.on('connect', () => {
    // What REST knows now: the active tasks, so the store starts from the truth after a reconnect.
    qc.invalidateQueries({ queryKey: keys.taskList({}) });
  });
  socket.on('job_updated', (e) => {
    const prev = jobs.byId[e.job];
    const job = patchJob(prev, e);
    if (!jobs.upsert(job)) return;
    // A task the panel has not listed yet is one it must hear about now, not at the next poll.
    if (!prev) {
      invalidate(keys.taskList({}));
      invalidate(keys.tasks);
    }
    const detailed = job.step != null && job.total != null && job.total > 0;
    qc.setQueryData<Job>(keys.task(e.job), (old) =>
      old
        ? {
            ...old,
            state: e.status as Job['state'],
            waiting_for: e.waiting_for ?? null,
            error: e.error ? { code: 'failed', message: e.error, detail: {} } : old.error,
            progress: detailed ? job.step! / job.total! : old.progress,
            step: detailed ? `${job.step}/${job.total}` : old.step,
            can_run_anyway: e.status === 'waiting' && /^(cuda|mps|xpu)/.test(e.waiting_for ?? ''),
          }
        : old,
    );
    if (isFinished(job.status)) {
      invalidate(keys.tasks);
      invalidate(keys.taskList({}));
      for (const key of AFFECTS[job.kind] ?? []) invalidate(key);
    } else if (job.kind === 'download') {
      // A model's row shows its download's progress: keep it current while the bytes move.
      invalidateSlowly(keys.runtime);
    }
  });
  socket.on('job_log', (e) => {
    for (const l of logListeners.get(e.job) ?? []) l(e.lines);
  });
  socket.on('jobs_changed', (e) => {
    jobs.remove(e.ids);
    invalidate(keys.tasks);
    invalidate(keys.taskList({}));
    invalidate(keys.runHistory({}));
  });
  socket.on('run_event', (e) => {
    const event = e.event as unknown as RunEvent;
    for (const l of runListeners.get(event.run_id) ?? []) l(event);
    // A run loads (and may evict) a model; the residency changed by the time its first event is out.
    if (event.type === 'run.started') {
      invalidate(keys.runtime);
      invalidate(keys.computeUsage);
    }
    // A finished or failed item is a new output; a finished run may be retried from the history.
    if (event.type === 'run.finished' || event.type === 'run.error') {
      invalidate(keys.outputs);
      invalidate(keys.runHistory({}));
      invalidate(keys.runtime);
      invalidate(keys.computeUsage);
    }
  });
  socket.on('model_loaded', () => {
    invalidate(keys.runtime);
    invalidate(keys.computeUsage);
  });
  socket.on('model_unloaded', () => {
    invalidate(keys.runtime);
    invalidate(keys.computeUsage);
  });
  socket.on('model_registered', () => {
    invalidate(keys.models);
    invalidate(keys.runtime);
  });
  socket.on('model_removed', () => {
    invalidate(keys.models);
    invalidate(keys.runtime);
  });
  socket.on('download_queued', () => {
    // A download is a task too: it belongs in the tasks sheet from the moment it is queued.
    invalidate(keys.runtime);
    invalidate(keys.taskList({}));
    invalidate(keys.tasks);
  });
  socket.on('download_finished', () => {
    invalidate(keys.runtime);
    invalidate(keys.models);
    invalidate(keys.assets);
    invalidate(keys.taskList({}));
    invalidate(keys.tasks);
  });
  socket.on('asset_ready', () => {
    invalidate(keys.assets);
    invalidate(keys.models);
  });
  socket.on('compute_changed', ({ usage }) => qc.setQueryData<ComputeUsage>(keys.computeUsage, usage as ComputeUsage));
  socket.on('settings_changed', () => {
    invalidate(keys.settings);
    invalidate(keys.engines);
  });
  socket.on('settings_error', () => invalidate(keys.settings));
  socket.on('remote_changed', () => invalidate(keys.remoteHosts));
  socket.on('training_queued', () => invalidate(keys.experiments));
  socket.on('training_running', () => invalidate(keys.experiments));
  socket.on('training_step', (e) => {
    qc.setQueryData<TrainingJob | undefined>(keys.trainingJob(e.job), (old) =>
      old
        ? {
            ...old,
            metrics: [...old.metrics.filter((m) => !(m.stage === e.stage && m.step === e.step)), { step: e.step, stage: e.stage, metrics: e.metrics }].sort((a, b) => a.step - b.step).slice(-100),
            metric_stages: old.metric_stages.includes(e.stage) ? old.metric_stages : [...old.metric_stages, e.stage],
          }
        : old,
    );
  });
  socket.on('training_finished', () => {
    invalidate(keys.experiments);
    invalidate(keys.models);
    qc.invalidateQueries({ queryKey: ['training', 'job'] });
  });
  socket.on('presets_changed', () => invalidate(keys.presets));
  socket.on('datasets_changed', () => {
    invalidate(keys.projects);
    qc.invalidateQueries({ queryKey: ['datasets'] });
  });
  socket.on('outputs_changed', () => invalidate(keys.outputs));
  socket.on('experiments_changed', () => invalidate(keys.experiments));
  socket.on('client_state_changed', () => undefined);
  socket.on('operation_progress', () => invalidate(keys.models));
  socket.io.on('reconnect', () => {
    for (const key of [keys.models, keys.outputs, keys.tasks, keys.taskList({}), keys.runtime, keys.computeUsage, keys.experiments, keys.projects, keys.engines, keys.settings, keys.presets]) qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ['datasets'] });
  });
  return socket;
}

export function disconnectSocket() {
  socket?.disconnect();
  socket = null;
}
