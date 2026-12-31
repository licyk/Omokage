import type { LocationQuery } from 'vue-router';
import type { components } from '@/api/schema';

export type TrackedGroup = components['schemas']['TrackedFolderGroupView'];
/** Undefined is the standalone workbench, null is all groups, and a string is one exact group. */
export type TrackedScope = string | null | undefined;

export function trackedScope(query: LocationQuery): TrackedScope {
  if ('group' in query) return typeof query.group === 'string' ? query.group : '';
  return query.tracked === '1' ? null : undefined;
}

export function trackedPaths(groups: readonly TrackedGroup[], scope: TrackedScope): string[] {
  return [...new Set(groups.filter((group) => scope === null || group.id === scope).flatMap((group) => group.paths))];
}
