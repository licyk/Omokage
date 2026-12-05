import { describe, expect, it } from 'vitest';
import { canGoUp, upFrom } from '@/components/folderPath';

describe('going up a folder listing', () => {
  it('leads to the folder above the one shown', () => {
    expect(upFrom({ path: 'E:\\PrivateData', parent: 'E:\\' })).toBe('E:\\');
    expect(canGoUp({ path: 'E:\\PrivateData', parent: 'E:\\' })).toBe(true);
  });

  it('leads from a drive root back to the list of drives', () => {
    // The reported case: a drive's root is its own parent, so the server sends no parent and the
    // button that only showed when one arrived left no way back to the drives.
    expect(upFrom({ path: 'E:\\', parent: '' })).toBe('');
    expect(canGoUp({ path: 'E:\\', parent: '' })).toBe(true);
  });

  it('has nowhere to go from the list of drives itself', () => {
    expect(upFrom({ path: '', parent: '' })).toBe('');
    expect(canGoUp({ path: '', parent: '' })).toBe(false);
  });

  it('has nowhere to go before a listing has arrived', () => {
    expect(upFrom(undefined)).toBe('');
    expect(canGoUp(undefined)).toBe(false);
  });
});
