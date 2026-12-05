import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, checked, fetchApi, saveBlob, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { Annotation, Candidate, CandidatePlan, CheckReport, Dataset, DatasetSummary, Duplicates, ImportReport, Named, Options, OutputRef, Sample, SamplePage } from '@/api/types';

type BatchAdded = { added: OutputRef[]; errors: string[] };
type CandidatesStarted = { run_id: string | null };
export const useProjects = () => useQuery({ queryKey: keys.projects, queryFn: () => unwrap<Named[]>(api.GET('/api/v1/projects')) });
/** Every dataset with its project and sample counts: what the training page browses. */
export const useAllDatasets = () =>
  useQuery({ queryKey: keys.allDatasets, queryFn: () => unwrap<DatasetSummary[]>(api.GET('/api/v1/datasets', {})) });
export const useDatasets = (project: MaybeRefOrGetter<string>) =>
  useQuery({
    queryKey: computed(() => keys.datasets(toValue(project))),
    queryFn: () => unwrap<Dataset[]>(api.GET('/api/v1/projects/{project_id}/datasets', { params: { path: { project_id: toValue(project) } } })),
    enabled: computed(() => !!toValue(project)),
  });

export type RowFilter = { q?: string; issue?: string; offset?: number; limit?: number };
export const useDatasetRows = (dataset: MaybeRefOrGetter<string>, filter: MaybeRefOrGetter<RowFilter>) =>
  useQuery({
    queryKey: computed(() => keys.datasetRows(toValue(dataset), { ...toValue(filter) })),
    queryFn: () =>
      unwrap<SamplePage>(api.GET('/api/v1/datasets/{dataset_id}/rows', { params: { path: { dataset_id: toValue(dataset) }, query: { query: toValue(filter).q, issue: toValue(filter).issue, offset: toValue(filter).offset, limit: toValue(filter).limit ?? 20 } } })),
    enabled: computed(() => !!toValue(dataset)),
  });
export const useDuplicates = (dataset: string) =>
  useQuery({ queryKey: keys.datasetDuplicates(dataset), queryFn: () => unwrap<Duplicates>(api.GET('/api/v1/datasets/{dataset_id}/duplicates', { params: { path: { dataset_id: dataset } } })), enabled: !!dataset });
export const useCandidates = (sample: MaybeRefOrGetter<string | null>) =>
  useQuery({
    queryKey: computed(() => keys.candidates(toValue(sample) ?? '')),
    queryFn: () => unwrap<Candidate[]>(api.GET('/api/v1/samples/{sample_id}/candidates', { params: { path: { sample_id: toValue(sample) ?? '' } } })),
    enabled: computed(() => !!toValue(sample)),
  });

export function useDatasetActions() {
  const qc = useQueryClient();
  const projects = () => qc.invalidateQueries({ queryKey: keys.projects });
  const datasets = () => qc.invalidateQueries({ queryKey: ['datasets'] });
  const rows = () => qc.invalidateQueries({ queryKey: ['datasets', 'rows'] });
  const outputs = () => qc.invalidateQueries({ queryKey: keys.outputs });
  const createProject = useMutation({ mutationFn: (name: string) => unwrap<Named>(api.POST('/api/v1/projects', { body: { name } as never })), onSuccess: projects });
  const renameProject = useMutation({ mutationFn: ({ id, name }: { id: string; name: string }) => unwrap<Named>(api.PATCH('/api/v1/projects/{project_id}', { params: { path: { project_id: id } }, body: { name } as never })), onSuccess: projects });
  const deleteProject = useMutation({ mutationFn: (id: string) => unwrap<Record<string, unknown>>(api.DELETE('/api/v1/projects/{project_id}', { params: { path: { project_id: id } } })), onSuccess: projects });
  const createDataset = useMutation({ mutationFn: ({ project, name }: { project: string; name: string }) => unwrap<Dataset>(api.POST('/api/v1/projects/{project_id}/datasets', { params: { path: { project_id: project } }, body: { name } as never })), onSuccess: datasets });
  const renameDataset = useMutation({ mutationFn: ({ id, name }: { id: string; name: string }) => unwrap<Dataset>(api.PATCH('/api/v1/datasets/{dataset_id}', { params: { path: { dataset_id: id } }, body: { name } as never })), onSuccess: datasets });
  const deleteDataset = useMutation({ mutationFn: (id: string) => unwrap<Record<string, unknown>>(api.DELETE('/api/v1/datasets/{dataset_id}', { params: { path: { dataset_id: id } } })), onSuccess: () => Promise.all([datasets(), projects()]) });
  const upload = useMutation({
    mutationFn: ({ dataset, file }: { dataset: string; file: File }) => {
      const form = new FormData();
      form.append('image', file);
      return unwrap<Sample>(api.POST('/api/v1/datasets/{dataset_id}/samples', { params: { path: { dataset_id: dataset } }, body: form as never, bodySerializer: (b) => b }));
    },
    onSuccess: rows,
  });
  const importFolder = useMutation({
    mutationFn: ({ dataset, path }: { dataset: string; path: string }) => unwrap<ImportReport>(api.POST('/api/v1/datasets/{dataset_id}/import', { params: { path: { dataset_id: dataset }, query: { path } } })),
    onSuccess: rows,
  });
  const checkImages = useMutation({ mutationFn: (dataset: string) => unwrap<CheckReport>(api.POST('/api/v1/datasets/{dataset_id}/check', { params: { path: { dataset_id: dataset } } })), onSuccess: rows });
  const saveSample = useMutation({ mutationFn: ({ id, body }: { id: string; body: Annotation }) => unwrap<Sample>(api.PUT('/api/v1/samples/{sample_id}', { params: { path: { sample_id: id } }, body: body as never })), onSuccess: rows });
  const deleteSample = useMutation({ mutationFn: (id: string) => unwrap<Record<string, unknown>>(api.DELETE('/api/v1/samples/{sample_id}', { params: { path: { sample_id: id } } })), onSuccess: rows });
  const setExcluded = useMutation({ mutationFn: ({ dataset, ids, excluded }: { dataset: string; ids: string[]; excluded: boolean }) => unwrap<Record<string, unknown>>(api.PUT('/api/v1/datasets/{dataset_id}/exclusion', { params: { path: { dataset_id: dataset }, query: { excluded } }, body: ids as never })), onSuccess: rows });
  const addOutput = useMutation({ mutationFn: ({ dataset, ref }: { dataset: string; ref: OutputRef }) => unwrap<Sample>(api.POST('/api/v1/datasets/{dataset_id}/outputs', { params: { path: { dataset_id: dataset }, query: { run_id: ref[0], item: ref[1] } } })), onSuccess: rows });
  const addOutputs = useMutation({
    mutationFn: ({ dataset, refs }: { dataset: string; refs: OutputRef[] }) => unwrap<BatchAdded>(api.POST('/api/v1/datasets/{dataset_id}/outputs/batch', { params: { path: { dataset_id: dataset } }, body: refs as never })),
    onSuccess: () => Promise.all([rows(), outputs()]),
  });
  const planCandidates = useMutation({ mutationFn: ({ dataset, body }: { dataset: string; body: { samples: string[]; options: Options } }) => unwrap<CandidatePlan>(api.POST('/api/v1/datasets/{dataset_id}/candidates/plan', { params: { path: { dataset_id: dataset } }, body: body as never })) });
  const generateCandidates = useMutation({
    mutationFn: ({ dataset, body }: { dataset: string; body: { samples: string[]; options: Options; incremental?: boolean } }) => unwrap<CandidatesStarted>(api.POST('/api/v1/datasets/{dataset_id}/candidates', { params: { path: { dataset_id: dataset } }, body: body as never })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['samples', 'candidates'] }),
  });
  const adopt = useMutation({ mutationFn: ({ sample, ref }: { sample: string; ref: OutputRef }) => unwrap<Record<string, unknown>>(api.POST('/api/v1/samples/{sample_id}/candidates/{run_id}/{item}/adopt', { params: { path: { sample_id: sample, run_id: ref[0], item: ref[1] } } })), onSuccess: rows });
  const prepare = useMutation({ mutationFn: ({ dataset, options }: { dataset: string; options: Options }) => unwrap<Record<string, unknown>>(api.POST('/api/v1/datasets/{dataset_id}/prepare', { params: { path: { dataset_id: dataset } }, body: options as never })) });
  return { createProject, renameProject, deleteProject, createDataset, renameDataset, deleteDataset, upload, importFolder, checkImages, saveSample, deleteSample, setExcluded, addOutput, addOutputs, planCandidates, generateCandidates, adopt, prepare };
}

/** Download a dataset as a zip of images and caption files. */
export async function exportDataset(dataset: string, name: string, reviewedOnly: boolean): Promise<void> {
  const response = await checked(await fetchApi(`datasets/${encodeURIComponent(dataset)}/export?reviewed=${reviewedOnly}`));
  saveBlob(await response.blob(), `${name}.zip`);
}
