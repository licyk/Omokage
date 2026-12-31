import { describe, expect, it } from 'vitest';
import { trackedPaths, trackedScope } from '@/components/trackedFolders';

const groups = [
  { id: 'opaque/a', label: 'First', paths: ['/images/a', '/images/shared'] },
  { id: 'opaque/b', label: 'Second', paths: ['/images/b', '/images/shared'] },
];

describe('tracked scope', () => {
  it('distinguishes an ordinary workbench from all tracked directories and an exact group', () => {
    expect(trackedScope({})).toBeUndefined();
    expect(trackedScope({ tracked: '1' })).toBeNull();
    expect(trackedScope({ tracked: '1', group: 'opaque/a' })).toBe('opaque/a');
    expect(trackedScope({ group: ['opaque/a', 'opaque/b'] })).toBe('');
  });
  it('deduplicates shared folders, removes disappeared groups and never falls back to another group', () => {
    expect(trackedPaths(groups, null)).toEqual(['/images/a', '/images/shared', '/images/b']);
    expect(trackedPaths(groups, 'opaque/a')).toEqual(['/images/a', '/images/shared']);
    expect(trackedPaths(groups.slice(1), 'opaque/a')).toEqual([]);
    expect(trackedPaths(groups, '')).toEqual([]);
  });
});
