import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { AssetInfo, ComputeInfo, ComputeUsage, DownloadProgress, EngineStatus, ModelInfo, Options, Plan, Presets, Readiness, RuntimeStatus } from '@/api/types';

/** The catalogue with each model's installation state (kept fresh by models_changed events). */
export const useModels = () => useQuery({ queryKey: keys.models, queryFn: async () => (await unwrap<ModelInfo[]>(api.GET('/api/v1/models'))) as ModelInfo[] });

/** Whether a model can run here and now: installed, enabled, compatible, licensed. */
export const useReadiness = (id: MaybeRefOrGetter<string | null>, backend: MaybeRefOrGetter<string>) =>
  useQuery({
    queryKey: computed(() => keys.readiness(toValue(id) ?? '', toValue(backend))),
    queryFn: () => unwrap<Readiness>(api.GET('/api/v1/models/{model_id}/readiness', { params: { path: { model_id: toValue(id) ?? '' }, query: { backend: toValue(backend) as 'auto' } } })),
    enabled: computed(() => !!toValue(id)),
  });

export const useComputeInfo = () => useQuery({ queryKey: keys.computeInfo, queryFn: () => unwrap<ComputeInfo>(api.GET('/api/v1/compute')) });
export const useComputeUsage = (enabled: MaybeRefOrGetter<boolean> = true) =>
  useQuery({ queryKey: keys.computeUsage, queryFn: () => unwrap<ComputeUsage>(api.GET('/api/v1/compute/usage')), enabled, refetchInterval: 5000 });

/** The models loaded in the server's process (kept fresh by model_loaded / model_unloaded events). */
export const useRuntime = () => useQuery({ queryKey: keys.runtime, queryFn: () => unwrap<RuntimeStatus>(api.GET('/api/v1/runtime')), refetchInterval: 30_000 });

export const useEngines = () => useQuery({ queryKey: keys.engines, queryFn: async () => (await unwrap<EngineStatus[]>(api.GET('/api/v1/engines'))) as EngineStatus[] });
export const useAssets = () => useQuery({ queryKey: keys.assets, queryFn: async () => (await unwrap<AssetInfo[]>(api.GET('/api/v1/assets'))) as AssetInfo[] });

export const usePresets = () =>
  useQuery({ queryKey: keys.presets, queryFn: async () => (await unwrap<Presets>(api.GET('/api/v1/presets'))) as Record<string, Partial<Options>> });

export function usePresetActions() {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: keys.presets });
  const save = useMutation({ mutationFn: ({ name, options }: { name: string; options: Record<string, unknown> }) => unwrap<Record<string, unknown>>(api.PUT('/api/v1/presets/{name}', { params: { path: { name } }, body: options as never })), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (name: string) => unwrap<Record<string, unknown>>(api.DELETE('/api/v1/presets/{name}', { params: { path: { name } } })), onSuccess: refresh });
  return { save, remove };
}

export function useModelActions() {
  const qc = useQueryClient();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: keys.models }), qc.invalidateQueries({ queryKey: keys.runtime })]);
  const download = useMutation({
    mutationFn: (id: string) => unwrap<DownloadProgress>(api.POST('/api/v1/models/{model_id}/download', { params: { path: { model_id: id } } })),
    onSuccess: (progress) => {
      qc.setQueryData(keys.runtime, (old: RuntimeStatus | undefined) => (old ? { ...old, downloads: [progress, ...(old.downloads ?? []).filter((d) => d.job_id !== progress.job_id)] } : old));
      refresh();
    },
  });
  const verify = useMutation({ mutationFn: (id: string) => unwrap<{ ok: boolean; checked?: number; bad?: string[]; issues?: Record<string, string> }>(api.POST('/api/v1/models/{model_id}/verify', { params: { path: { model_id: id } } })), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: string) => unwrap<{ removed: number }>(api.DELETE('/api/v1/models/{model_id}', { params: { path: { model_id: id } } })), onSuccess: refresh });
  const identify = useMutation({ mutationFn: (path: string) => unwrap<string[]>(api.POST('/api/v1/models/identify', { params: { query: { path } } })) });
  const importFolder = useMutation({
    mutationFn: ({ model, path }: { model: string; path: string }) => unwrap<Record<string, unknown>>(api.POST('/api/v1/models/{model_id}/import', { params: { path: { model_id: model }, query: { path } } })),
    onSuccess: refresh,
  });
  const register = useMutation({
    mutationFn: ({ name, path, template }: { name: string; path: string; template: string | null }) => unwrap<{ id: string; revision: string }>(api.POST('/api/v1/models/register', { params: { query: { name, path, template: template ?? undefined } } })),
    onSuccess: refresh,
  });
  return { download, verify, remove, identify, importFolder, register };
}

export function useAssetActions() {
  const qc = useQueryClient();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: keys.assets }), qc.invalidateQueries({ queryKey: keys.models })]);
  const download = useMutation({ mutationFn: (sha: string) => unwrap<Record<string, unknown>>(api.POST('/api/v1/assets/{sha256}/download', { params: { path: { sha256: sha } } })), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (sha: string) => unwrap<{ removed: string }>(api.DELETE('/api/v1/assets/{sha256}', { params: { path: { sha256: sha } } })), onSuccess: refresh });
  return { download, remove };
}

export function useEngineActions() {
  const qc = useQueryClient();
  const refresh = () => Promise.all([qc.invalidateQueries({ queryKey: keys.engines }), qc.invalidateQueries({ queryKey: keys.models }), qc.invalidateQueries({ queryKey: keys.settings })]);
  const configure = useMutation({ mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) => unwrap<Record<string, unknown>>(api.PATCH('/api/v1/engines/{name}', { params: { path: { name: id } }, body: patch as never })), onSuccess: refresh });
  return { configure };
}

export function useReleaseCompute() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (device: string) => unwrap<Record<string, unknown>>(api.POST('/api/v1/compute/{device}/release', { params: { path: { device } } })),
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: keys.runtime }), qc.invalidateQueries({ queryKey: keys.computeUsage })]),
  });
}

/** What a run would do before it runs: the model revision, device and resolved options. */
export const usePlan = () =>
  useMutation({ mutationFn: (options: Record<string, unknown>) => unwrap<Plan>(api.POST('/api/v1/runs/plan', { body: options as never })) });

