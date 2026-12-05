import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { api, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { AppMeta, SettingsPatch, SettingsView } from '@/api/types';

export const useMeta = () => useQuery({ queryKey: keys.meta, queryFn: () => unwrap<AppMeta>(api.GET('/api/v1/meta')), staleTime: 60_000 });

export const useSettings = () => useQuery({ queryKey: keys.settings, queryFn: () => unwrap<SettingsView>(api.GET('/api/v1/settings')) });

export function useUpdateSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: SettingsPatch) => unwrap<SettingsView>(api.PATCH('/api/v1/settings', { body: patch as never })),
    onSuccess: (data: SettingsView) => qc.setQueryData(keys.settings, data),
  });
}

export async function getClientState<T>(key: string): Promise<T | null> {
  return unwrap<T>(api.GET('/api/v1/client-state/{key}', { params: { path: { key } } }));
}

export async function putClientState(key: string, value: unknown): Promise<void> {
  await unwrap<unknown>(api.PUT('/api/v1/client-state/{key}', { params: { path: { key } }, body: value as never }));
}
