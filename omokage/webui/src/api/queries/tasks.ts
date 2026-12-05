import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { Job, JobLog, JobPage, RunLogEvent, WorkerLog } from '@/api/types';
import { useJobsStore } from '@/stores/jobs';

export type TaskFilter = { state?: string; kind?: string; limit?: number; offset?: number };
type RetryResult = { id?: string; run_id?: string };
type Removed = { removed: number };

/** Scheduled tasks in the workbench's one shape. The list is REST; live progress comes from the store. */
export const useTaskList = (filter: MaybeRefOrGetter<TaskFilter> = {}) =>
  useQuery({
    queryKey: computed(() => keys.taskList({ ...toValue(filter) })),
    queryFn: () => unwrap<JobPage>(api.GET('/api/v1/tasks', { params: { query: toValue(filter) } })),
  });

export const useTask = (id: MaybeRefOrGetter<string | null>) =>
  useQuery({
    queryKey: computed(() => keys.task(toValue(id) ?? '')),
    queryFn: () => unwrap<Job>(api.GET('/api/v1/tasks/{key}', { params: { path: { key: toValue(id) ?? '' } } })),
    enabled: computed(() => !!toValue(id)),
  });

/** The task's own log lines after ``offset``; an image job's run events are in its run log. */
export async function fetchTaskLog(id: string, offset = 0): Promise<JobLog> {
  return unwrap<JobLog>(api.GET('/api/v1/tasks/{key}/log', { params: { path: { key: id }, query: { offset, limit: 100 } } }));
}

export const useWorkerLog = (id: MaybeRefOrGetter<string | null>) =>
  useQuery({
    queryKey: computed(() => keys.trainingLog(toValue(id) ?? '')),
    queryFn: () => unwrap<WorkerLog>(api.GET('/api/v1/training/{job}/log', { params: { path: { job: toValue(id) ?? '' } } })),
    enabled: computed(() => !!toValue(id)),
  });

/** The run log of an image job, newest last; ``tail`` reads the last page. */
export async function fetchRunLog(id: string, tail: boolean): Promise<RunLogEvent[]> {
  return unwrap<RunLogEvent[]>(api.GET('/api/v1/jobs/{run_id}/log', { params: { path: { run_id: id }, query: tail ? { tail: true, limit: 100 } : { limit: 100 } } }));
}

export function useTaskActions() {
  const qc = useQueryClient();
  const store = useJobsStore();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: keys.tasks }), qc.invalidateQueries({ queryKey: keys.runHistory({}) })]);
  const put = (job: Job) => {
    store.upsert({ id: job.id, kind: job.kind, model: '', status: job.state, waiting_for: job.waiting_for, priority: 0, error: job.error?.message ?? null, resources: {}, created_at: null, started_at: null, finished_at: null, origin: job.origin, step: null, total: null });
    qc.setQueryData(keys.task(job.id), job);
  };
  const cancel = useMutation({ mutationFn: (id: string) => unwrap<Job>(api.POST('/api/v1/tasks/{key}/cancel', { params: { path: { key: id } } })), onSuccess: put });
  const runAnyway = useMutation({ mutationFn: (id: string) => unwrap<Job>(api.POST('/api/v1/tasks/{key}/run-anyway', { params: { path: { key: id } } })), onSuccess: put });
  const setPriority = useMutation({ mutationFn: ({ id, priority }: { id: string; priority: number }) => unwrap<Job>(api.POST('/api/v1/tasks/{key}/priority', { params: { path: { key: id } }, body: { priority } })), onSuccess: put });
  const retry = useMutation({
    mutationFn: ({ id, failedOnly }: { id: string; failedOnly?: boolean }) => unwrap<RetryResult>(api.POST('/api/v1/tasks/{key}/retry', { params: { path: { key: id }, query: { failed_only: failedOnly } } })),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => unwrap<Removed>(api.DELETE('/api/v1/tasks/{key}', { params: { path: { key: id } } })),
    onSuccess: (_r, id) => {
      store.remove([id]);
      qc.removeQueries({ queryKey: keys.task(id) });
      void refresh();
    },
  });
  const clear = useMutation({ mutationFn: (state: string) => unwrap<Removed>(api.DELETE('/api/v1/tasks', { params: { query: { state } } })), onSuccess: () => refresh() });
  return { cancel, runAnyway, setPriority, retry, remove, clear };
}
