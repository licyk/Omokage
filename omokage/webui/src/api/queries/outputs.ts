import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, checked, fetchApi, readLines, saveBlob, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { Options, Output, OutputDetail, OutputRef, RefilterRequest, ResultItem, RunEvent, RunHistory, Snapshot } from '@/api/types';

type RefilterResult = { text: string };
export type OutputFilter = { q?: string; model?: string; favourite?: boolean; before?: number; limit?: number };

export const useOutputs = (filter: MaybeRefOrGetter<OutputFilter>) =>
  useQuery({
    queryKey: computed(() => keys.outputList({ ...toValue(filter) })),
    queryFn: () => unwrap<Output[]>(api.GET('/api/v1/outputs', { params: { query: { query: toValue(filter).q, model: toValue(filter).model, favourite: toValue(filter).favourite, before: toValue(filter).before, limit: toValue(filter).limit ?? 50 } } })),
  });

export const useOutput = (ref: MaybeRefOrGetter<OutputRef | null>) =>
  useQuery({
    queryKey: computed(() => (toValue(ref) ? keys.output(...toValue(ref)!) : ['outputs', 'detail', 'none'])),
    queryFn: () => unwrap<OutputDetail>(api.GET('/api/v1/outputs/{run_id}/{item}', { params: { path: { run_id: toValue(ref)![0], item: toValue(ref)![1] } } })),
    enabled: computed(() => !!toValue(ref)),
  });

export const useRunHistory = (filter: MaybeRefOrGetter<{ status?: string; limit?: number; offset?: number }>) =>
  useQuery({
    queryKey: computed(() => keys.runHistory({ ...toValue(filter) })),
    queryFn: () => unwrap<RunHistory[]>(api.GET('/api/v1/jobs', { params: { query: toValue(filter) } })),
  });

/** The options an output was made with, to run it again. */
export async function fetchOutputRequest(run: string, item: number): Promise<{ options: Options; name: string; has_input: boolean }> {
  return unwrap<{ options: Options; name: string; has_input: boolean }>(api.GET('/api/v1/outputs/{run_id}/{item}/request', { params: { path: { run_id: run, item } } }));
}

export function useOutputActions() {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: keys.outputs });
  const rename = useMutation({ mutationFn: ({ run, item, name }: { run: string; item: number; name: string }) => unwrap<OutputDetail>(api.PATCH('/api/v1/outputs/{run_id}/{item}', { params: { path: { run_id: run, item }, query: { name } } })), onSuccess: refresh });
  const favourite = useMutation({ mutationFn: ({ run, item, value }: { run: string; item: number; value: boolean }) => unwrap<Record<string, unknown>>(api.PUT('/api/v1/outputs/{run_id}/{item}/favourite', { params: { path: { run_id: run, item }, query: { value } } })), onSuccess: refresh });
  const refilter = useMutation({
    mutationFn: ({ run, item, body }: { run: string; item: number; body: RefilterRequest }) => unwrap<RefilterResult>(api.POST('/api/v1/outputs/{run_id}/{item}/refilter', { params: { path: { run_id: run, item } }, body })) as Promise<RefilterResult>,
    onSuccess: refresh,
  });
  const hide = useMutation({ mutationFn: (ids: OutputRef[]) => unwrap<{ removed: number }>(api.POST('/api/v1/outputs/delete', { body: ids as never })), onSuccess: refresh });
  return { rename, favourite, refilter, hide };
}

/** The selected outputs as one JSON file. */
export async function exportOutputs(ids: OutputRef[]): Promise<ResultItem[]> {
  return unwrap<ResultItem[]>(api.POST('/api/v1/outputs/export', { body: ids as never }));
}

/** Download the selected outputs (images and captions) as one zip, streamed by the server. */
export async function downloadOutputsZip(ids: OutputRef[]): Promise<void> {
  const response = await checked(await fetchApi('outputs/zip', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(ids) }));
  saveBlob(await response.blob(), 'omokage-outputs.zip');
}

/** A finished run's state and items, as a stream of events would have built them. */
export async function fetchRun(id: string): Promise<Snapshot> {
  return unwrap<Snapshot>(api.GET('/api/v1/runs/{run_id}', { params: { path: { run_id: id } } }));
}

export type RunBody = { images?: File[]; sources?: string[]; retain?: boolean; save?: string; deep?: boolean; options: Options };

/** Submit an image job to the queue and return its run id. */
export async function submitJob(body: RunBody): Promise<string> {
  const form = new FormData();
  for (const source of body.sources ?? []) form.append('source', source);
  for (const file of body.images ?? []) form.append('images', file);
  if (body.retain) form.append('retain', 'true');
  if (body.save) form.append('save', body.save);
  if (body.deep) form.append('deep', 'true');
  form.append('options', JSON.stringify(body.options));
  return (await unwrap<{ run_id: string }>(api.POST('/api/v1/jobs', { body: form as never, bodySerializer: (b) => b }))).run_id;
}

/** Run images in the foreground: the server streams one JSON event per line until the run ends. */
export async function streamRun(body: RunBody, apply: (event: RunEvent) => void, signal: AbortSignal): Promise<void> {
  const form = new FormData();
  for (const source of body.sources ?? []) form.append('source', source);
  for (const file of body.images ?? []) form.append('images', file);
  if (body.retain) form.append('retain', 'true');
  if (body.save) form.append('save', body.save);
  if (body.deep) form.append('deep', 'true');
  form.append('options', JSON.stringify(body.options));
  const response = await checked(await fetchApi('runs', { method: 'POST', headers: { Accept: 'application/x-ndjson' }, body: form, signal }));
  await readLines(response, (event) => apply(event as RunEvent));
}

export async function cancelRun(id: string): Promise<Snapshot> {
  return unwrap<Snapshot>(api.POST('/api/v1/runs/{run_id}/cancel', { params: { path: { run_id: id } } }));
}
