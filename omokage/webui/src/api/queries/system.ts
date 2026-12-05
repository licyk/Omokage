import { useMutation, useQuery } from '@tanstack/vue-query';
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { api, unwrap } from '@/api/client';
import { keys } from '@/api/queries/keys';
import type { BrowseListing, Doctor, RemoteHosts, StorageRepair } from '@/api/types';

export const useRemoteHosts = () => useQuery({ queryKey: keys.remoteHosts, queryFn: () => unwrap<RemoteHosts>(api.GET('/api/v1/remote/hosts')) });
export const useDoctor = (enabled: boolean) => useQuery({ queryKey: keys.doctor, queryFn: () => unwrap<Doctor>(api.GET('/api/v1/doctor')), enabled });
export const useBrowse = (path: MaybeRefOrGetter<string>, files: MaybeRefOrGetter<boolean>, enabled: MaybeRefOrGetter<boolean>) =>
  useQuery({
    queryKey: computed(() => keys.browse(toValue(path), toValue(files))),
    queryFn: () => unwrap<BrowseListing>(api.GET('/api/v1/storage/browse', { params: { query: { path: toValue(path), files: toValue(files) } } })),
    enabled,
  });

export function useStorageActions() {
  const check = useMutation({
    mutationFn: ({ old, moved, fix }: { old: string; moved: string; fix?: boolean }) => unwrap<StorageRepair>(api.POST('/api/v1/storage/check', { params: { query: { old, new: moved, fix } } })),
  });
  return { check };
}

/** Load, unload, release or read the status of a remote host's models. */
export function useRemoteHostActions() {
  const control = useMutation({ mutationFn: ({ name, action, body }: { name: string; action: 'load' | 'status' | 'unload' | 'release'; body: Record<string, unknown> }) => unwrap<Record<string, unknown>>(api.POST('/api/v1/remote/hosts/{name}/{action}', { params: { path: { name, action } }, body: body as never })) });
  return { control };
}
