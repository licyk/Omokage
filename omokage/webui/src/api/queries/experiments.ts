import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
type RunResult = { job?: string };
import type { Experiment, ExperimentPlan, MetricPage, TrainOptions, TrainingJob, TrainingMethod, ValidationRow } from '@/api/types';

export const useExperiments = () => useQuery({ queryKey: keys.experiments, queryFn: () => unwrap<Experiment[]>(api.GET('/api/v1/experiments')) });
export const useTrainingMethods = (model: MaybeRefOrGetter<string>) =>
  useQuery({ queryKey: computed(() => keys.trainingMethods(toValue(model))), queryFn: () => unwrap<Record<string, TrainingMethod>>(api.GET('/api/v1/training-methods/{model}', { params: { path: { model: toValue(model) } } })) });
export const useExperimentPlan = (id: MaybeRefOrGetter<string | null>) =>
  useQuery({ queryKey: computed(() => keys.experimentPlan(toValue(id) ?? '')), queryFn: () => unwrap<ExperimentPlan>(api.GET('/api/v1/experiments/{key}/plan', { params: { path: { key: toValue(id) ?? '' } } })), enabled: computed(() => !!toValue(id)) });
export const useTrainingJob = (id: MaybeRefOrGetter<string | null>) =>
  useQuery({ queryKey: computed(() => keys.trainingJob(toValue(id) ?? '')), queryFn: () => unwrap<TrainingJob>(api.GET('/api/v1/training/{job}', { params: { path: { job: toValue(id) ?? '' } } })), enabled: computed(() => !!toValue(id)) });
export const useTrainingMetrics = (id: MaybeRefOrGetter<string | null>, stage: MaybeRefOrGetter<string>) =>
  useQuery({
    queryKey: computed(() => keys.trainingMetrics(toValue(id) ?? '', toValue(stage))),
    queryFn: () => unwrap<MetricPage>(api.GET('/api/v1/training/{job}/metrics', { params: { path: { job: toValue(id) ?? '' }, query: { stage: toValue(stage), limit: 100 } } })),
    enabled: computed(() => !!toValue(id)),
  });
export const useExperimentValidation = (id: MaybeRefOrGetter<string | null>, signature: MaybeRefOrGetter<string | null>) =>
  useQuery({
    queryKey: computed(() => keys.experimentValidation(toValue(id) ?? '', toValue(signature) ?? '')),
    queryFn: () => unwrap<ValidationRow[]>(api.GET('/api/v1/experiments/{key}/validation', { params: { path: { key: toValue(id) ?? '' }, query: { signature: toValue(signature) ?? '' } } })),
    enabled: computed(() => !!toValue(id) && !!toValue(signature)),
  });

export function useExperimentActions() {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: keys.experiments });
  const save = useMutation({
    mutationFn: ({ id, name, options }: { id: string | null; name: string; options: TrainOptions }) =>
      id
        ? unwrap<Experiment>(api.PUT('/api/v1/experiments/{key}', { params: { path: { key: id } }, body: { name, options } as never }))
        : unwrap<Experiment>(api.POST('/api/v1/experiments', { body: { name, options } as never })),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: string) => unwrap<Record<string, unknown>>(api.DELETE('/api/v1/experiments/{key}', { params: { path: { key: id } } })), onSuccess: refresh });
  const run = useMutation({
    mutationFn: ({ id, through, force }: { id: string; through: string; force?: boolean }) => unwrap<RunResult>(api.POST('/api/v1/experiments/{key}/run', { params: { path: { key: id }, query: { through, force } } })),
    onSuccess: refresh,
  });
  const cancel = useMutation({ mutationFn: (id: string) => unwrap<Record<string, unknown>>(api.POST('/api/v1/training/{job}/cancel', { params: { path: { job: id } } })), onSuccess: (_r, id) => qc.invalidateQueries({ queryKey: keys.trainingJob(id) }) });
  return { save, remove, run, cancel };
}
